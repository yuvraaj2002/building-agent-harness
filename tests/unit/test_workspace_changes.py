from harness.settings.workspace import WorkspaceSettingsStore
import subprocess

from fastapi.testclient import TestClient

from harness.api.app import create_app
from harness.providers import DEFAULT_MODEL
from harness.api.services.workspace_changes import WorkspaceChangesService


def git(root, *args):
    return subprocess.run(
        ["git", "-C", str(root), "-c", "user.name=Test", "-c", "user.email=test@example.com", *args],
        check=True, capture_output=True,
    )


def test_changes_list_tracks_head_and_untracked_in_workspace(tmp_path):
    git(tmp_path, "init")
    root = tmp_path / "nested"
    root.mkdir()
    (root / "modified.py").write_text("original\n")
    (root / "deleted.py").write_text("delete\n")
    (root / "old.py").write_text("rename\n")
    (tmp_path / "outside.py").write_text("outside\n")
    git(tmp_path, "add", ".")
    git(tmp_path, "commit", "-m", "initial")
    (root / "modified.py").write_text("changed\n")
    git(tmp_path, "add", "nested/modified.py")
    (root / "deleted.py").unlink()
    git(tmp_path, "mv", "nested/old.py", "nested/new.py")
    (root / "untracked.py").write_text("new\n")
    (tmp_path / "outside.py").write_text("changed outside\n")
    result = WorkspaceChangesService().list_for_root(root)
    assert result["is_git_repo"] and not result["truncated"]
    assert {item["path"]: item["status"] for item in result["changes"]} == {
        "modified.py": "modified", "deleted.py": "deleted",
        "new.py": "renamed", "untracked.py": "untracked",
    }


def test_changes_without_git_and_before_first_commit(tmp_path):
    assert WorkspaceChangesService().list_for_root(tmp_path) == {"is_git_repo": False, "changes": [], "truncated": False}
    git(tmp_path, "init")
    (tmp_path / "added.py").write_text("added")
    git(tmp_path, "add", "added.py")
    (tmp_path / "new.py").write_text("new")
    result = WorkspaceChangesService().list_for_root(tmp_path)
    assert {item["path"]: item["status"] for item in result["changes"]} == {
        "added.py": "added", "new.py": "untracked",
    }


def test_changes_endpoint_resolves_session_workspace(tmp_path):
    root = tmp_path / "project"
    root.mkdir()
    git(root, "init")
    (root / "new.py").write_text("new")
    with TestClient(create_app()) as client:
        session_id = client.post("/sessions", json={"workspace_id": WorkspaceSettingsStore(client.app.state.sessions.data_root).register(root)[0]}).json()["id"]
        response = client.get(f"/sessions/{session_id}/files/changes")
        assert response.status_code == 200
        assert response.json()["changes"] == [{"path": "new.py", "status": "untracked"}]
        assert client.get("/sessions/missing/files/changes").status_code == 404
