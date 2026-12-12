import json
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from harness.api.app import create_app
from harness.api.store import SessionStore
from harness.types import ToolCall


def git(repo, *args):
    return subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True).stdout.decode().strip()


def commit(repo):
    git(repo, "add", ".")
    git(repo, "-c", "user.name=Test", "-c", "user.email=test@example.com", "commit", "-m", "snapshot")
    return git(repo, "rev-parse", "HEAD")


@pytest.fixture
def setup(tmp_path, monkeypatch):
    repo = tmp_path / "source"
    repo.mkdir()
    git(repo, "init")
    (repo / "code.py").write_text("committed\n")
    sha = commit(repo)
    monkeypatch.setenv("HARNESS_DB_PATH", str(tmp_path / "state" / "sessions.db"))
    app = create_app()
    with TestClient(app, raise_server_exceptions=False) as client:
        yield repo, sha, app, client


def test_dirty_requires_approval_and_tools_read_committed_copy(setup):
    from harness.api.runtime_factory import build_runtime_for_session

    repo, sha, app, client = setup
    (repo / "code.py").write_text("staged\n")
    git(repo, "add", ".")
    (repo / "code.py").write_text("unstaged\n")
    (repo / "untracked").write_text("new")
    before = git(repo, "status", "--porcelain")
    body = {"repo": str(repo), "baseline_sha": sha}
    denied = client.post("/sessions", json=body)
    assert denied.status_code == 409
    assert denied.json()["detail"]["error"] == "local_changes_require_confirmation"
    assert not (app.state.sessions.db_path.parent / "workspaces").exists()
    approved = client.post("/sessions", json={**body, "exclude_local_changes": True})
    assert approved.status_code == 201
    session = app.state.sessions.get(approved.json()["id"])
    workspace = Path(session.workspace)
    assert session.source_repo == str(repo)
    assert session.baseline_sha == sha
    assert git(workspace, "rev-parse", "HEAD") == sha
    assert git(workspace, "rev-parse", "--abbrev-ref", "HEAD") == "HEAD"
    assert (workspace / "code.py").read_text() == "committed\n"
    assert not (workspace / "untracked").exists()
    assert git(repo, "status", "--porcelain") == before
    _, model, registry = build_runtime_for_session(session)
    try:
        result = registry.execute(ToolCall(id="read", name="read_file", arguments={"path": "code.py"}))
        assert result.result == "committed\n"
        escape = registry.execute(ToolCall(id="escape", name="read_file", arguments={"path": str(repo / "code.py")}))
        assert escape.error is not None
    finally:
        model.close()
    # Deleting history deliberately retains files, including the managed worktree.
    assert client.delete(f"/sessions/{session.id}").status_code == 204
    assert workspace.exists()


def test_exact_sha_used_after_head_advances_and_sessions_do_not_share_directories(setup):
    repo, sha, _, client = setup
    (repo / "code.py").write_text("new commit\n")
    commit(repo)
    body = {"repo": str(repo), "baseline_sha": sha}
    first = client.post("/sessions", json=body).json()
    second = client.post("/sessions", json=body).json()
    assert first["workspace"] != second["workspace"]
    assert (Path(first["workspace"]) / "code.py").read_text() == "committed\n"
    assert client.get(f"/sessions/{first['id']}").json()["baseline_sha"] == sha


def test_edit_and_check_tools_are_scoped_to_managed_sessions(setup, monkeypatch):
    from harness.api.runtime_factory import build_runtime_for_session

    repo, sha, app, client = setup
    created = client.post("/sessions", json={"repo": str(repo), "baseline_sha": sha})
    assert created.status_code == 201
    session = app.state.sessions.get(created.json()["id"])
    monkeypatch.setenv("HARNESS_RUN_CHECKS", json.dumps({
        str(repo): {
            "verify": [sys.executable, "-c", "print(open('code.py').read().strip())"],
        },
    }))

    _, legacy_model, legacy = build_runtime_for_session(
        session.model_copy(update={"workspace": str(repo), "source_repo": None, "baseline_sha": None}),
    )
    _, model, registry = build_runtime_for_session(session)
    try:
        assert legacy.get("apply_patch") is None
        assert legacy.get("run_check") is None
        patch = (
            "diff --git a/code.py b/code.py\n"
            "--- a/code.py\n+++ b/code.py\n"
            "@@ -1 +1 @@\n-committed\n+updated\n"
        )
        result = registry.execute(ToolCall(id="edit", name="apply_patch", arguments={"patch": patch}))
        assert result.error is None, result
        assert (repo / "code.py").read_text() == "committed\n"

        status = registry.execute(ToolCall(id="status", name="git_status", arguments={}))
        assert status.result["unstaged"] == ["code.py"]
        check = registry.execute(ToolCall(id="check", name="run_check", arguments={"name": "verify"}))
        assert check.error is None, check
        assert check.result["exit_code"] == 0
        assert check.result["stdout"].strip() == "updated"
        assert registry.get("git_show") is not None
    finally:
        legacy_model.close()
        model.close()

    monkeypatch.delenv("HARNESS_RUN_CHECKS")
    _, model, registry = build_runtime_for_session(session)
    try:
        assert registry.get("apply_patch") is not None
        assert registry.get("run_check") is None
    finally:
        model.close()


def test_invalid_requests_and_missing_commits(setup, tmp_path):
    repo, sha, _, client = setup
    assert client.post("/sessions", json={"repo": str(repo)}).status_code == 422
    assert client.post("/sessions", json={"repo": str(repo), "baseline_sha": "HEAD"}).status_code == 422
    assert client.post("/sessions", json={"baseline_sha": sha}).status_code == 422
    assert client.post("/sessions", json={"repo": str(repo), "baseline_sha": "0" * 40}).status_code == 400
    blob = git(repo, "rev-parse", "HEAD:code.py")
    assert client.post("/sessions", json={"repo": str(repo), "baseline_sha": blob}).status_code == 400
    empty = tmp_path / "empty"
    empty.mkdir()
    git(empty, "init")
    assert client.post("/sessions", json={"repo": str(empty), "baseline_sha": sha}).status_code == 409
    assert client.post("/sessions", json={"repo": str(repo), "baseline_sha": sha, "exclude_local_changes": "true"}).status_code == 422


def test_save_failure_removes_worktree_and_registration(setup, monkeypatch):
    repo, sha, app, client = setup
    before = git(repo, "worktree", "list", "--porcelain")
    def fail(*args, **kwargs):
        raise RuntimeError("database failure")
    monkeypatch.setattr(app.state.sessions, "create", fail)
    assert client.post("/sessions", json={"repo": str(repo), "baseline_sha": sha}).status_code == 500
    assert git(repo, "worktree", "list", "--porcelain") == before
    assert not list((app.state.sessions.db_path.parent / "workspaces").iterdir())
    assert not list(app.state.transcripts.data_root.rglob("transcript.jsonl"))


def test_checkout_failure_cleans_partial_worktree(setup, monkeypatch):
    from harness.workspaces import manager
    repo, sha, _, client = setup
    original = manager.git
    before = git(repo, "worktree", "list", "--porcelain")
    def fail_after_checkout(directory, *args, **kwargs):
        result = original(directory, *args, **kwargs)
        if "add" in args and "worktree" in args:
            raise RuntimeError("simulated checkout failure")
        return result
    monkeypatch.setattr(manager, "git", fail_after_checkout)
    assert client.post("/sessions", json={"repo": str(repo), "baseline_sha": sha}).status_code == 500
    assert git(repo, "worktree", "list", "--porcelain") == before


def test_hooks_and_smudge_filters_do_not_execute(setup):
    repo, _, _, client = setup
    marker = repo.parent / "executed"
    (repo / ".gitattributes").write_text("code.py filter=custom\n")
    sha = commit(repo)
    hook = repo / ".git" / "hooks" / "post-checkout"
    hook.write_text(f"#!/bin/sh\ntouch '{marker}'\n")
    hook.chmod(0o755)
    git(repo, "config", "filter.custom.smudge", f"touch '{marker}'; cat")
    git(repo, "config", "filter.custom.required", "true")
    git(repo, "config", "filter.custom.clean", f"touch '{marker}'; cat")
    git(repo, "config", "filter.custom.process", f"touch '{marker}'; cat")
    assert client.post("/sessions", json={"repo": str(repo), "baseline_sha": sha}).status_code == 201
    assert not marker.exists()


def test_migrates_existing_database_without_inventing_baseline(tmp_path):
    db = tmp_path / "legacy.db"
    with sqlite3.connect(db) as connection:
        connection.execute("""CREATE TABLE sessions (
            id TEXT PRIMARY KEY, created_at TEXT, updated_at TEXT, model TEXT,
            workspace TEXT, input_tokens INTEGER DEFAULT 0, output_tokens INTEGER DEFAULT 0,
            messages_json TEXT DEFAULT '[]')""")
        connection.execute("INSERT INTO sessions (id, created_at, updated_at, workspace) VALUES ('old', '2026-12-08T00:00:00Z', '2026-12-08T00:00:00Z', '/original')")
    for _ in range(2):
        store = SessionStore(db)
        old = store.get("old")
        assert old.workspace == "/original"
        assert old.source_repo is None and old.baseline_sha is None
        store.save(old)
        store.close()
