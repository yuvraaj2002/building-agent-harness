import json

import pytest
from fastapi.testclient import TestClient

from harness.api.app import create_app


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("HARNESS_DATA_DIR", str(tmp_path / "data"))
    with TestClient(create_app(), base_url="http://127.0.0.1", client=("127.0.0.1", 12345)) as test_client:
        yield test_client


def create_workspace(client, tmp_path, name):
    path = tmp_path / name
    path.mkdir()
    response = client.post("/workspaces", json={"path": str(path)})
    assert response.status_code == 200, response.text
    return response.json()["id"]


def create_session(client, workspace_id):
    response = client.post("/sessions", json={"workspace_id": workspace_id})
    assert response.status_code == 201, response.text
    return response.json()["id"]


def test_workspace_session_pages_are_stable_and_isolated(client, tmp_path):
    workspace_id = create_workspace(client, tmp_path, "one")
    other_id = create_workspace(client, tmp_path, "two")
    sessions = [create_session(client, workspace_id) for _ in range(5)]
    create_session(client, other_id)

    first = client.get(f"/workspaces/{workspace_id}/sessions", params={"limit": 2}).json()
    second = client.get(f"/workspaces/{workspace_id}/sessions", params={
        "limit": 2, "cursor": first["next_cursor"],
    }).json()
    third = client.get(f"/workspaces/{workspace_id}/sessions", params={
        "limit": 2, "cursor": second["next_cursor"],
    }).json()
    ids = [item["id"] for page in (first, second, third) for item in page["items"]]
    assert len(ids) == len(set(ids)) == 5
    assert set(ids) == set(sessions)
    assert first["next_cursor"] and second["next_cursor"]
    assert third["next_cursor"] is None
    assert all(item["title"] == "New conversation" for page in (first, second, third) for item in page["items"])
    assert client.get(f"/workspaces/{other_id}/sessions").json()["items"][0]["id"] not in ids


def test_workspace_session_list_validation_and_damaged_sessions(client, tmp_path):
    workspace_id = create_workspace(client, tmp_path, "one")
    sid = create_session(client, workspace_id)
    store = client.app.state.sessions
    transcript = store.open_transcript(sid)
    transcript.path.unlink()
    assert client.get(f"/workspaces/{workspace_id}/sessions").json()["items"] == []
    assert client.get("/workspaces/unknown/sessions").status_code == 404
    assert client.get(f"/workspaces/{workspace_id}/sessions", params={"limit": 0}).status_code == 422
    assert client.get(f"/workspaces/{workspace_id}/sessions", params={"limit": 101}).status_code == 422
    assert client.get(f"/workspaces/{workspace_id}/sessions", params={"cursor": "bad"}).status_code == 400


def test_session_title_metadata_is_first_user_message_and_survives_reload(client, tmp_path, monkeypatch):
    from types import SimpleNamespace

    workspace_id = create_workspace(client, tmp_path, "one")
    sid = create_session(client, workspace_id)
    assert client.put(f"/sessions/{sid}/settings", json={
        "provider": "openrouter", "model": "example/model:free",
    }).status_code == 200
    monkeypatch.setattr(
        "harness.api.services.session_execution.build_runtime_for_session",
        lambda *args, **kwargs: (
            SimpleNamespace(advance=lambda *a, **k: None, last_run_usage=None,
                            wait_for_idle=lambda: None, is_idle=lambda: True),
            SimpleNamespace(close=lambda: None), None,
        ),
    )
    assert client.post(f"/sessions/{sid}/messages", json={
        "content": "  Build   a robust pagination API with a title that is long enough to truncate at a word boundary please  ",
    }).status_code == 200
    summary = client.get(f"/workspaces/{workspace_id}/sessions").json()["items"][0]
    assert summary["title"] == "Build a robust pagination API with a title that is long enough to truncate at a"
    assert len(summary["title"]) <= 80
    assert summary["updated_at"] >= summary["created_at"]
    metadata = json.loads((client.app.state.sessions.open_transcript(sid).path.parent / "meta.json").read_text())
    assert metadata["title"] == summary["title"]
    assert client.get(f"/sessions/{sid}").json()["title"] == summary["title"]
    from harness.api.store import SessionRepository
    reloaded = SessionRepository(client.app.state.sessions.transcripts).get(sid)
    assert reloaded.title == summary["title"]
    assert client.delete(f"/sessions/{sid}/messages").status_code == 200
    assert client.post(f"/sessions/{sid}/messages", json={"content": "A later conversation"}).status_code == 200
    assert client.get(f"/workspaces/{workspace_id}/sessions").json()["items"][0]["title"] == summary["title"]


def test_old_metadata_without_title_uses_new_conversation(client, tmp_path):
    workspace_id = create_workspace(client, tmp_path, "one")
    sid = create_session(client, workspace_id)
    path = client.app.state.sessions.open_transcript(sid).path.parent / "meta.json"
    metadata = json.loads(path.read_text())
    metadata.pop("title")
    path.write_text(json.dumps(metadata))
    item = client.get(f"/workspaces/{workspace_id}/sessions").json()["items"][0]
    assert item["id"] == sid
    assert item["title"] == "New conversation"


def test_scalar_openapi_documents_settings_and_session_listing(client):
    schema = client.get("/openapi.json").json()
    session = schema["paths"]["/sessions/{session_id}"]
    assert "patch" not in session
    assert "application data directory" in schema["paths"]["/sessions"]["post"]["description"]
    assert "transcript" in session["get"]["description"]
    assert "stored artifacts" in session["delete"]["description"]
    settings = schema["paths"]["/sessions/{session_id}/settings"]
    assert "replace" in settings["put"]["description"].lower()
    assert "credentials" in settings["put"]["description"].lower()
    assert "both clears" in settings["put"]["description"]
    assert "settings.json" in schema["paths"]["/sessions/{session_id}/messages"]["post"]["description"]
    request = schema["components"]["schemas"]["CreateMessageRequest"]["properties"]
    assert set(request) == {"content", "skill_names"}
    assert "get" in schema["paths"]["/workspaces"]
    assert "resets events.jsonl" in schema["paths"]["/sessions/{session_id}/messages"]["delete"]["description"].lower()
    assert "summarizes" in schema["paths"]["/sessions/{session_id}/compact"]["post"]["description"].lower()
    assert "does not start inference" in schema["paths"]["/sessions/{session_id}/context"]["get"]["description"].lower()
    listing = schema["paths"]["/workspaces/{workspace_id}/sessions"]["get"]
    assert "cursor" in listing["description"]
    assert listing["parameters"][1]["description"]
    scalar = client.get("/scalar")
    assert scalar.status_code == 200
    assert "openapi.json" in scalar.text
