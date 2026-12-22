import pytest
from fastapi.testclient import TestClient

from harness.api.app import create_app
from harness.providers import DEFAULT_MODEL
from harness.session_events import TranscriptStore
from harness.settings.workspace import WorkspaceSettings, WorkspaceSettingsStore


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


def test_deleting_individual_and_all_chats_preserves_workspace_settings(tmp_path):
    workspace = tmp_path / "project"
    workspace.mkdir()
    app = create_app()
    settings = WorkspaceSettings(disabled_tools=["apply_patch"])
    with TestClient(app) as client:
        first = client.post("/sessions", json=session_payload(workspace)).json()["id"]
        second = client.post("/sessions", json=session_payload(workspace)).json()["id"]
        directory = app.state.sessions.open_transcript(first).path.parents[2]
        data_root = app.state.sessions.data_root
        WorkspaceSettingsStore(data_root).save(workspace, settings)
        (directory / "unrelated.json").write_text("keep shared data")

        assert client.delete(f"/sessions/{first}").status_code == 204
        assert (directory / "settings.json").is_file()
        response = client.delete("/workspaces", params={"path": str(workspace)})
        assert response.status_code == 200
        assert response.json()["deleted_session_ids"] == [second]
        assert not (directory / "sessions").exists()
        assert not (directory / "workspace.json").exists()
        assert (directory / "unrelated.json").read_text() == "keep shared data"
        assert WorkspaceSettingsStore(data_root).load(workspace) == settings
        assert client.post("/sessions", json=session_payload(workspace)).is_success
        assert WorkspaceSettingsStore(data_root).load(workspace) == settings


@pytest.mark.parametrize("depth", [0, 1, 2, 3])
def test_delete_workspace_refuses_linked_app_data_directories(tmp_path, depth):
    workspace = tmp_path / "project"
    workspace.mkdir()
    transcripts = TranscriptStore(tmp_path / "data")
    sessions = transcripts.session_path(workspace_root=workspace, session_id="s").parents[1]
    path = (transcripts.data_root, sessions.parents[1], sessions.parent, sessions)[depth]
    path.parent.mkdir(parents=True, exist_ok=True)
    external = tmp_path / "outside"
    sentinel = external / sessions.relative_to(path) / "s" / "events.jsonl"
    sentinel.parent.mkdir(parents=True)
    sentinel.write_text("keep outside storage")
    path.symlink_to(external, target_is_directory=True)

    with pytest.raises(ValueError, match="Unsafe app-data directory"):
        transcripts.delete_workspace(workspace)
    assert path.is_symlink()
    assert sentinel.read_text() == "keep outside storage"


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
