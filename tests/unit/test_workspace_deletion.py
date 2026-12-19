from fastapi.testclient import TestClient

from harness.api.app import create_app
from harness.providers import DEFAULT_MODEL


def session_payload(workspace):
    return {"provider": "deepseek", "model": DEFAULT_MODEL, "workspace_path": str(workspace)}


def test_delete_workspace_preserves_files_and_other_chats(tmp_path):
    workspace = tmp_path / "project"
    workspace.mkdir()
    file = workspace / "code.py"
    file.write_text("keep me")
    other = tmp_path / "other"
    other.mkdir()
    app = create_app()
    with TestClient(app) as client:
        first = client.post("/sessions", json=session_payload(workspace)).json()["id"]
        second = client.post("/sessions", json=session_payload(workspace)).json()["id"]
        unrelated = client.post("/sessions", json=session_payload(other)).json()["id"]
        first_directory = app.state.sessions.open_transcript(first).path.parent
        second_directory = app.state.sessions.open_transcript(second).path.parent
        response = client.delete("/workspaces", params={"path": str(workspace)})
        assert response.status_code == 200
        assert set(response.json()["deleted_session_ids"]) == {first, second}
        assert client.get(f"/sessions/{first}").status_code == 404
        assert client.get(f"/sessions/{unrelated}").status_code == 200
        assert not first_directory.exists()
        assert not second_directory.exists()
        assert not first_directory.parents[1].exists()
        assert file.read_text() == "keep me"


def test_delete_workspace_rejects_active_runs_before_deleting(tmp_path):
    workspace = tmp_path / "project"
    workspace.mkdir()
    app = create_app()
    with TestClient(app) as client:
        first = client.post("/sessions", json=session_payload(workspace)).json()["id"]
        second = client.post("/sessions", json=session_payload(workspace)).json()["id"]
        assert app.state.sessions.reserve_run(second)
        storage_directory = app.state.sessions.open_transcript(second).path.parents[2]
        try:
            assert client.delete("/workspaces", params={"path": str(workspace)}).status_code == 409
            assert (storage_directory / "workspace.json").is_file()
            assert client.get(f"/sessions/{first}").status_code == 200
            assert client.get(f"/sessions/{second}").status_code == 200
        finally:
            app.state.sessions.release_run(second)
