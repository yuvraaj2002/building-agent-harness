from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from harness.api.app import create_app


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("HARNESS_DATA_DIR", str(tmp_path / "data"))
    with TestClient(create_app(), base_url="http://127.0.0.1", client=("127.0.0.1", 12345)) as client:
        yield client


def register(client, tmp_path, name):
    path = tmp_path / name
    path.mkdir()
    response = client.post("/workspaces", json={"path": str(path)})
    assert response.status_code == 200
    return {"id": response.json()["id"], "path": str(path.resolve())}


def test_list_empty_registry_does_not_create_it(client):
    registry = client.app.state.sessions.data_root / "workspaces"
    assert client.get("/workspaces").json() == {"items": []}
    assert not registry.exists()


def test_list_workspaces_is_stable_and_retains_unavailable_folders(client, tmp_path, monkeypatch):
    first = register(client, tmp_path, "one")
    second = register(client, tmp_path, "two")
    Path(first["path"]).rmdir()

    def unexpected_inspection(*args, **kwargs):
        raise AssertionError("Listing must not inspect project repositories")

    monkeypatch.setattr("harness.workspaces.inspection.WorkspaceInspector.inspect", unexpected_inspection)
    expected = {"items": sorted([first, second], key=lambda item: (item["path"], item["id"]))}
    assert client.get("/workspaces").json() == expected
    assert client.get("/workspaces").json() == expected


def test_list_skips_damaged_and_linked_entries_with_warning(client, tmp_path, caplog):
    good = register(client, tmp_path, "good")
    damaged = register(client, tmp_path, "damaged")
    registry = client.app.state.sessions.data_root / "workspaces"
    (registry / damaged["id"] / "workspace.json").write_text("not json")
    (registry / ("f" * 64)).symlink_to(registry / good["id"], target_is_directory=True)
    (registry / "not-an-id").mkdir()

    response = client.get("/workspaces")

    assert response.status_code == 200
    assert response.json() == {"items": [good]}
    assert damaged["id"] in caplog.text
    assert "f" * 64 in caplog.text


def test_registry_read_failure_is_visible(client, tmp_path, monkeypatch):
    register(client, tmp_path, "one")
    registry = client.app.state.sessions.data_root / "workspaces"
    original = Path.iterdir

    def denied(path):
        if path == registry:
            raise PermissionError("registry unavailable")
        return original(path)

    monkeypatch.setattr(Path, "iterdir", denied)
    response = client.get("/workspaces")

    assert response.status_code == 500
    assert "Could not list workspace registry" in response.json()["detail"]


def test_list_and_sessions_include_transcript_workspaces_without_settings_file(client, tmp_path):
    registered = register(client, tmp_path, "registered-repo")
    legacy_dir = tmp_path / "legacy-repo"
    legacy_dir.mkdir()
    legacy_session = client.app.state.sessions.create(workspace=str(legacy_dir))
    from harness.session_events import workspace_id
    legacy_id = workspace_id(legacy_dir)

    assert not (client.app.state.sessions.data_root / "workspaces" / legacy_id / "settings.json").exists()

    listed = client.get("/workspaces")
    assert listed.status_code == 200
    expected = sorted(
        [registered, {"id": legacy_id, "path": str(legacy_dir.resolve())}],
        key=lambda item: (item["path"], item["id"]),
    )
    assert listed.json() == {"items": expected}

    sessions_resp = client.get(f"/workspaces/{legacy_id}/sessions")
    assert sessions_resp.status_code == 200
    assert [item["id"] for item in sessions_resp.json()["items"]] == [legacy_session.id]

    new_chat_resp = client.post("/sessions", json={"workspace_id": legacy_id})
    assert new_chat_resp.status_code == 201
    assert new_chat_resp.json()["workspace"] == str(legacy_dir.resolve())

    # Also recover older pre-workspace.json namespaces directly from session_started events.
    (client.app.state.sessions.data_root / "workspaces" / legacy_id / "workspace.json").unlink()
    listed_without_metadata = client.get("/workspaces")
    assert listed_without_metadata.status_code == 200
    assert listed_without_metadata.json() == {"items": expected}
    assert client.get(f"/workspaces/{legacy_id}/sessions").status_code == 200
