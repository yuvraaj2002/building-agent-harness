import json
import subprocess
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from harness.api.app import create_app
from harness.types import ToolCall


def git(repo, *args):
    return subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True).stdout.decode().strip()


def commit(repo):
    git(repo, "add", ".")
    git(repo, "-c", "user.name=Test", "-c", "user.email=test@example.com", "commit", "-m", "snapshot")
    return git(repo, "rev-parse", "HEAD")


@pytest.fixture
def setup(tmp_path):
    repo = tmp_path / "source"
    repo.mkdir()
    git(repo, "init")
    (repo / "code.py").write_text("committed\n")
    sha = commit(repo)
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
    assert not (app.state.transcripts.data_root / "worktrees").exists()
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


def test_quick_open_searches_only_files_in_the_session_worktree(setup):
    repo, sha, _, client = setup
    (repo / "code-source-only.py").write_text("source")
    created = client.post("/sessions", json={
        "repo": str(repo), "baseline_sha": sha, "exclude_local_changes": True,
    })
    assert created.status_code == 201
    workspace = Path(created.json()["workspace"])
    (workspace / "nested").mkdir()
    (workspace / "nested" / "code-helper.py").write_text("helper")
    (workspace / ".gitignore").write_text("code-ignored.py\n")
    (workspace / "code-ignored.py").write_text("ignored")
    (workspace / "code-link.py").symlink_to(repo / "code-source-only.py")
    url = f"/sessions/{created.json()['id']}/files"

    result = client.get(f"{url}/search", params={"query": "CODE"})
    assert result.status_code == 200
    assert result.json()[:2] == ["code.py", "nested/code-helper.py"]
    assert {"code-source-only.py", "code-ignored.py", "code-link.py"}.isdisjoint(result.json())
    assert client.get(f"{url}/search", params={"query": "nested/code"}).json()[0] == "nested/code-helper.py"
    assert client.get(url, params={"path": "nested/code-helper.py", "preview": "true"}).json() == {"content": "helper"}


def test_edit_tools_work_directly_and_checks_remain_managed(setup, monkeypatch):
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
        assert legacy.get("apply_patch") is not None
        assert legacy.get("git_status") is not None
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


def test_direct_sessions_edit_selected_folders_without_worktrees(setup, tmp_path):
    from harness.api.runtime_factory import build_runtime_for_session

    repo, _, app, client = setup
    plain = tmp_path / "plain"
    plain.mkdir()
    (plain / "code.py").write_text("committed\n")
    (repo / "code.py").write_text("local change\n")
    for folder, has_git in ((plain, False), (repo, True)):
        response = client.post("/sessions", json={"repo": str(folder)})
        assert response.status_code == 201
        session = app.state.sessions.get(response.json()["id"])
        assert session.workspace == str(folder)
        assert session.source_repo is None
        assert session.baseline_sha is None
        _, model, registry = build_runtime_for_session(session)
        try:
            assert registry.get("apply_patch") is not None
            assert (registry.get("git_status") is not None) == has_git
            assert registry.get("run_check") is None
            if not has_git:
                patch = (
                    "diff --git a/code.py b/code.py\n"
                    "--- a/code.py\n+++ b/code.py\n"
                    "@@ -1 +1 @@\n-committed\n+updated\n"
                )
                result = registry.execute(ToolCall(id="edit", name="apply_patch", arguments={"patch": patch}))
                assert result.error is None, result
                assert (folder / "code.py").read_text() == "updated\n"
        finally:
            model.close()
    assert (repo / "code.py").read_text() == "local change\n"
    assert not (app.state.transcripts.data_root / "worktrees").exists()


def test_invalid_requests_and_missing_commits(setup, tmp_path):
    repo, sha, _, client = setup
    direct = client.post("/sessions", json={"repo": str(repo)})
    assert direct.status_code == 201
    assert direct.json()["workspace"] == str(repo)
    assert direct.json()["baseline_sha"] is None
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
        raise RuntimeError("session creation failure")
    monkeypatch.setattr(app.state.sessions, "create", fail)
    assert client.post("/sessions", json={"repo": str(repo), "baseline_sha": sha}).status_code == 500
    assert git(repo, "worktree", "list", "--porcelain") == before
    assert not list((app.state.transcripts.data_root / "worktrees").iterdir())
    assert not list(app.state.transcripts.data_root.rglob("transcript.jsonl"))


def test_checkout_failure_cleans_partial_worktree(setup, monkeypatch):
    from harness.workspaces import manager
    repo, sha, _, client = setup
    original = manager.GitRepository.run
    before = git(repo, "worktree", "list", "--porcelain")
    def fail_after_checkout(repository, *args, **kwargs):
        result = original(repository, *args, **kwargs)
        if "add" in args and "worktree" in args:
            raise RuntimeError("simulated checkout failure")
        return result
    monkeypatch.setattr(manager.GitRepository, "run", fail_after_checkout)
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


def test_replays_legacy_session_start_without_inventing_baseline(tmp_path):
    from harness.api.store import SessionStore
    from harness.session_events.events import SessionEvent, SessionEventType
    from harness.session_events.transcript import TranscriptStore

    legacy_workspace = tmp_path / "original"
    legacy_workspace.mkdir()
    transcripts = TranscriptStore(tmp_path / "data")
    transcript = transcripts.open_session(workspace_root=legacy_workspace, session_id="old")
    transcript.append(SessionEvent(
        type=SessionEventType.SESSION_STARTED,
        payload={"session_id": "old", "workspace": str(legacy_workspace)},
    ))

    for _ in range(2):
        old = SessionStore(transcripts).get("old")
        assert old.workspace == str(legacy_workspace)
        assert old.source_repo is None and old.baseline_sha is None


def _image_session(client, repo, sha):
    created = client.post("/sessions", json={"repo": str(repo), "baseline_sha": sha})
    assert created.status_code == 201
    return created.json()["id"], Path(created.json()["workspace"])


@pytest.mark.parametrize(("name", "media_type"), [
    ("photo.png", "image/png"),
    ("photo.jpg", "image/jpeg"),
    ("photo.jpeg", "image/jpeg"),
    ("animation.gif", "image/gif"),
    ("photo.webp", "image/webp"),
    ("photo.avif", "image/avif"),
    ("photo.bmp", "image/bmp"),
    ("icon.ico", "image/x-icon"),
    ("vector.SVG", "image/svg+xml"),
])
def test_image_preview_serves_inline_image_bytes(setup, name, media_type):
    repo, sha, _, client = setup
    session_id, workspace = _image_session(client, repo, sha)
    payload = b"\x89PNG\r\n\x1a\nimage-fixture-bytes"
    (workspace / name).write_bytes(payload)

    response = client.get(f"/sessions/{session_id}/files/image", params={"path": name})

    assert response.status_code == 200
    assert response.content == payload
    assert response.headers["content-type"] == media_type
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["content-security-policy"] == "sandbox"
    assert response.headers["x-content-type-options"] == "nosniff"


@pytest.mark.parametrize("name", ["notes.txt", "document.pdf", "README", "photo.heic"])
def test_image_preview_rejects_other_file_types(setup, name):
    repo, sha, _, client = setup
    session_id, workspace = _image_session(client, repo, sha)
    (workspace / name).write_bytes(b"not-an-image")

    response = client.get(f"/sessions/{session_id}/files/image", params={"path": name})

    assert response.status_code == 415


def test_image_preview_reports_missing_and_non_files(setup):
    repo, sha, _, client = setup
    session_id, workspace = _image_session(client, repo, sha)
    (workspace / "folder.png").mkdir()
    url = f"/sessions/{session_id}/files/image"

    assert client.get(url, params={"path": "missing.png"}).status_code == 404
    assert client.get(url, params={"path": "folder.png"}).status_code == 422


def test_image_preview_rejects_paths_outside_workspace(setup, tmp_path):
    repo, sha, _, client = setup
    session_id, workspace = _image_session(client, repo, sha)
    outside = tmp_path / "outside.png"
    outside.write_bytes(b"outside")
    (workspace / "escape.png").symlink_to(outside)
    url = f"/sessions/{session_id}/files/image"

    for path in ("../outside.png", str(outside), "escape.png"):
        assert client.get(url, params={"path": path}).status_code == 422


def test_image_preview_enforces_size_limit(setup, monkeypatch):
    from harness.api.services import files

    repo, sha, _, client = setup
    session_id, workspace = _image_session(client, repo, sha)
    (workspace / "large.png").write_bytes(b"x" * 9)
    monkeypatch.setattr(files, "MAX_IMAGE_PREVIEW_BYTES", 8)

    response = client.get(f"/sessions/{session_id}/files/image", params={"path": "large.png"})

    assert response.status_code == 413
