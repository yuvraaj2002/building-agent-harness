"""Unit and API tests for Phase 1 Workspace Inspector endpoints."""

from pathlib import Path
import subprocess
from unittest.mock import MagicMock

from fastapi.testclient import TestClient
import pytest

from harness.api.app import create_app
from harness.api.services import workspace_inspector


def _git(root: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [
            "git",
            "-C",
            str(root),
            "-c",
            "user.name=Test",
            "-c",
            "user.email=test@example.com",
            *args,
        ],
        check=True,
        capture_output=True,
        text=True,
    )


def _init_repo(root: Path, branch: str = "main") -> None:
    root.mkdir(parents=True, exist_ok=True)
    _git(root, "init", "-b", branch)
    _git(root, "config", "user.name", "Test")
    _git(root, "config", "user.email", "test@example.com")
    (root / "tracked.txt").write_text("line1\nline2\nline3\n")
    _git(root, "add", "tracked.txt")
    _git(root, "commit", "-m", "initial")


def _make_client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    data_dir = tmp_path / "data"
    data_dir.mkdir(exist_ok=True)
    monkeypatch.setenv("HARNESS_DATA_DIR", str(data_dir))
    return TestClient(create_app(), base_url="http://127.0.0.1", client=("127.0.0.1", 1234))


def _register(client: TestClient, workspace: Path) -> str:
    resp = client.post("/workspaces", json={"path": str(workspace)})
    assert resp.status_code == 200
    return resp.json()["id"]


def test_inspector_non_git_workspace(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    workspace = tmp_path / "plain"
    workspace.mkdir()
    with _make_client(tmp_path, monkeypatch) as client:
        ws_id = _register(client, workspace)
        resp = client.get(f"/workspaces/{ws_id}/inspector")
        assert resp.status_code == 200
        body = resp.json()
        assert body["machine_name"]
        assert body["workspace_path"] == str(workspace.resolve())
        assert isinstance(body["editors"], list)
        assert body["git"] == {
            "is_git_repo": False,
            "branch": None,
            "detached": False,
            "upstream": None,
            "branches": [],
            "ahead": 0,
            "behind": 0,
            "changed_files": 0,
            "insertions": 0,
            "deletions": 0,
            "has_uncommitted_changes": False,
        }


def test_inspector_clean_repo_and_changes_numstat(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    workspace = tmp_path / "repo"
    _init_repo(workspace)
    with _make_client(tmp_path, monkeypatch) as client:
        ws_id = _register(client, workspace)
        clean = client.get(f"/workspaces/{ws_id}/inspector")
        assert clean.status_code == 200
        assert clean.json()["git"] == {
            "is_git_repo": True,
            "branch": "main",
            "detached": False,
            "upstream": None,
            "branches": ["main"],
            "ahead": 0,
            "behind": 0,
            "changed_files": 0,
            "insertions": 0,
            "deletions": 0,
            "has_uncommitted_changes": False,
        }

        # Modified unstaged (-1 line, +2 lines), staged new file (+2 lines),
        # binary staged file (ignored in numstat), and untracked file.
        (workspace / "tracked.txt").write_text("line1\nupdated\nadded\nline3\n")
        (workspace / "staged.txt").write_text("a\nb\n")
        _git(workspace, "add", "staged.txt")
        (workspace / "blob.bin").write_bytes(b"\x00\x01\x02\xff")
        _git(workspace, "add", "blob.bin")
        (workspace / "untracked.txt").write_text("u1\n")

        dirty = client.get(f"/workspaces/{ws_id}/inspector")
        assert dirty.status_code == 200
        git_status = dirty.json()["git"]
        assert git_status["changed_files"] == 4
        assert git_status["insertions"] == 4
        assert git_status["deletions"] == 1
        assert git_status["has_uncommitted_changes"] is True


def test_inspector_unborn_repo_uses_cached_numstat(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    workspace = tmp_path / "unborn"
    workspace.mkdir()
    _git(workspace, "init", "-b", "main")
    (workspace / "new.txt").write_text("one\ntwo\n")
    _git(workspace, "add", "new.txt")
    with _make_client(tmp_path, monkeypatch) as client:
        ws_id = _register(client, workspace)
        resp = client.get(f"/workspaces/{ws_id}/inspector")
        assert resp.status_code == 200
        git_status = resp.json()["git"]
        assert git_status["is_git_repo"] is True
        assert git_status["branch"] == "main"
        assert git_status["changed_files"] == 1
        assert git_status["insertions"] == 2
        assert git_status["deletions"] == 0
        assert git_status["has_uncommitted_changes"] is True


def test_checkout_branch_success_and_validation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    workspace = tmp_path / "repo"
    _init_repo(workspace)
    _git(workspace, "checkout", "-b", "feat/example")
    (workspace / "feat.txt").write_text("feature\n")
    _git(workspace, "add", "feat.txt")
    _git(workspace, "commit", "-m", "feat commit")
    _git(workspace, "switch", "main")

    with _make_client(tmp_path, monkeypatch) as client:
        ws_id = _register(client, workspace)
        info = client.get(f"/workspaces/{ws_id}/inspector").json()["git"]
        assert set(info["branches"]) == {"main", "feat/example"}

        switched = client.post(
            f"/workspaces/{ws_id}/git/checkout",
            json={"branch": "feat/example"},
        )
        assert switched.status_code == 200
        assert switched.json()["branch"] == "feat/example"
        assert switched.json()["git"]["branch"] == "feat/example"

        # Option injection rejected with 400.
        assert client.post(
            f"/workspaces/{ws_id}/git/checkout",
            json={"branch": "-f"},
        ).status_code == 400

        # Unknown branch rejected with 400.
        assert client.post(
            f"/workspaces/{ws_id}/git/checkout",
            json={"branch": "does-not-exist"},
        ).status_code == 400

        # Origin guard on POST.
        assert client.post(
            f"/workspaces/{ws_id}/git/checkout",
            json={"branch": "main"},
            headers={"origin": "https://example.com"},
        ).status_code == 403


def test_commit_and_push_flows(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    workspace = tmp_path / "repo"
    _init_repo(workspace)

    with _make_client(tmp_path, monkeypatch) as client:
        ws_id = _register(client, workspace)

        # Nothing to commit or push -> 400.
        empty_resp = client.post(
            f"/workspaces/{ws_id}/git/commit-push",
            json={"message": "noop", "push": True},
        )
        assert empty_resp.status_code == 400
        assert empty_resp.json()["detail"] == "Nothing to commit or push."

        # Make a change; blank message -> 400.
        (workspace / "tracked.txt").write_text("changed\n")
        blank_resp = client.post(
            f"/workspaces/{ws_id}/git/commit-push",
            json={"message": "   ", "push": False},
        )
        assert blank_resp.status_code == 400

        # Commit only (push=False) succeeds.
        commit_only = client.post(
            f"/workspaces/{ws_id}/git/commit-push",
            json={"message": "first change", "stage_all": True, "push": False},
        )
        assert commit_only.status_code == 200
        data = commit_only.json()
        assert data["committed"] is True
        assert data["pushed"] is False
        assert data["commit_sha"]
        assert data["branch"] == "main"
        assert data["error"] is None
        assert data["git"]["has_uncommitted_changes"] is False

        # stage_all=False with only unstaged change -> 400.
        (workspace / "tracked.txt").write_text("unstaged only\n")
        unstaged = client.post(
            f"/workspaces/{ws_id}/git/commit-push",
            json={"message": "should fail", "stage_all": False, "push": False},
        )
        assert unstaged.status_code == 400
        assert unstaged.json()["detail"]

        # Push failure after commit -> 200 with committed=True, pushed=False, error.
        _git(workspace, "remote", "add", "origin", str(tmp_path / "missing-remote.git"))
        failed_push = client.post(
            f"/workspaces/{ws_id}/git/commit-push",
            json={"message": "commit before failed push", "stage_all": True, "push": True},
        )
        assert failed_push.status_code == 200
        fp_data = failed_push.json()
        assert fp_data["committed"] is True
        assert fp_data["pushed"] is False
        assert fp_data["commit_sha"]
        assert fp_data["error"]
        assert fp_data["git"]["has_uncommitted_changes"] is False

        # Detached HEAD with push=True -> 400.
        _git(workspace, "checkout", "--detach", "HEAD")
        detached_resp = client.post(
            f"/workspaces/{ws_id}/git/commit-push",
            json={"message": "detached push", "push": True},
        )
        assert detached_resp.status_code == 400
        assert detached_resp.json()["detail"] == "Cannot push from a detached HEAD."


def test_commit_and_push_pushes_existing_ahead_commits(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    remote = tmp_path / "remote.git"
    subprocess.run(["git", "init", "--bare", str(remote)], check=True, capture_output=True)
    workspace = tmp_path / "repo"
    _init_repo(workspace)
    _git(workspace, "remote", "add", "origin", str(remote))
    _git(workspace, "push", "-u", "origin", "main")

    (workspace / "tracked.txt").write_text("ahead line\n")
    _git(workspace, "add", "tracked.txt")
    _git(workspace, "commit", "-m", "ahead commit")

    with _make_client(tmp_path, monkeypatch) as client:
        ws_id = _register(client, workspace)
        before = client.get(f"/workspaces/{ws_id}/inspector").json()["git"]
        assert before["upstream"] == "origin/main"
        assert before["ahead"] == 1
        assert before["behind"] == 0
        assert before["has_uncommitted_changes"] is False

        resp = client.post(
            f"/workspaces/{ws_id}/git/commit-push",
            json={"message": "", "push": True},
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["committed"] is False
        assert body["pushed"] is True
        assert body["commit_sha"] is None
        assert body["error"] is None
        assert body["git"]["ahead"] == 0


def test_open_workspace_targets(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    workspace = tmp_path / "repo"
    workspace.mkdir()
    popen_mock = MagicMock()
    monkeypatch.setattr(workspace_inspector.subprocess, "Popen", popen_mock)
    monkeypatch.setattr(workspace_inspector.sys, "platform", "darwin")
    monkeypatch.setattr(
        workspace_inspector.shutil,
        "which",
        lambda name: "/usr/local/bin/code" if name == "code" else None,
    )
    monkeypatch.setattr(workspace_inspector, "_macos_app_exists", lambda _app: False)

    with _make_client(tmp_path, monkeypatch) as client:
        ws_id = _register(client, workspace)

        finder = client.post(f"/workspaces/{ws_id}/open", json={"target": "finder"})
        assert finder.status_code == 200
        assert finder.json() == {"opened": True, "target": "finder"}
        assert popen_mock.call_args.args[0] == ["open", str(workspace.resolve())]
        assert popen_mock.call_args.kwargs["start_new_session"] is True

        vscode = client.post(f"/workspaces/{ws_id}/open", json={"target": "vscode"})
        assert vscode.status_code == 200
        assert vscode.json() == {"opened": True, "target": "vscode"}
        assert popen_mock.call_args.args[0] == ["/usr/local/bin/code", str(workspace.resolve())]

        cursor = client.post(f"/workspaces/{ws_id}/open", json={"target": "cursor"})
        assert cursor.status_code == 400


def test_inspector_unknown_workspace_returns_404(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    with _make_client(tmp_path, monkeypatch) as client:
        assert client.get("/workspaces/missing/inspector").status_code == 404
        assert client.post("/workspaces/missing/open", json={"target": "finder"}).status_code == 404
        assert client.post(
            "/workspaces/missing/git/checkout", json={"branch": "main"},
        ).status_code == 404
        assert client.post(
            "/workspaces/missing/git/commit-push", json={"message": "x"},
        ).status_code == 404


def test_inspector_detached_head_and_rename_record(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    workspace = tmp_path / "repo"
    _init_repo(workspace)
    _git(workspace, "mv", "tracked.txt", "renamed.txt")
    _git(workspace, "commit", "-m", "rename commit")
    full_sha = _git(workspace, "rev-parse", "HEAD").stdout.strip()
    _git(workspace, "checkout", "--detach", "HEAD")

    # Stage a rename so porcelain v2 emits a `2 ` record with an extra NUL token.
    _git(workspace, "mv", "renamed.txt", "1 looks-like-record.txt")
    _git(workspace, "commit", "-m", "prep rename")
    _git(workspace, "mv", "1 looks-like-record.txt", "final.txt")
    det_sha = _git(workspace, "rev-parse", "HEAD").stdout.strip()
    assert det_sha != full_sha

    with _make_client(tmp_path, monkeypatch) as client:
        ws_id = _register(client, workspace)
        git_status = client.get(f"/workspaces/{ws_id}/inspector").json()["git"]
        assert git_status["detached"] is True
        assert git_status["branch"] == det_sha[:7]
        assert git_status["changed_files"] == 1
        assert git_status["has_uncommitted_changes"] is True


def test_macos_computer_name_cached(monkeypatch: pytest.MonkeyPatch) -> None:
    workspace_inspector._macos_computer_name.cache_clear()
    calls: list[list[str]] = []

    def fake_run(cmd: list[str], **_kwargs: object) -> subprocess.CompletedProcess[str]:
        calls.append(cmd)
        return subprocess.CompletedProcess(cmd, 0, stdout="Test Mac\n", stderr="")

    monkeypatch.setattr(workspace_inspector.sys, "platform", "darwin")
    monkeypatch.setattr(workspace_inspector.subprocess, "run", fake_run)
    try:
        assert workspace_inspector.get_machine_name() == "Test Mac"
        assert workspace_inspector.get_machine_name() == "Test Mac"
        assert len(calls) == 1
    finally:
        workspace_inspector._macos_computer_name.cache_clear()
