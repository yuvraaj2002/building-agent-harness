import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from harness.api.app import create_app


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("HARNESS_DATA_DIR", str(tmp_path / "data"))
    with TestClient(create_app(), base_url="http://127.0.0.1", client=("127.0.0.1", 12345)) as test_client:
        yield test_client


def setup_session(client, tmp_path):
    workspace = tmp_path / "workspace"
    workspace.mkdir(exist_ok=True)
    response = client.post("/workspaces", json={"path": str(workspace)})
    assert response.status_code == 200, response.text
    workspace_id = response.json()["id"]
    response = client.post("/sessions", json={"workspace_id": workspace_id})
    assert response.status_code == 201, response.text
    return workspace_id, response.json()["id"]


def settings_path(client, session_id):
    return client.app.state.sessions.open_transcript(session_id).path.parent / "settings.json"


def test_created_settings_empty_and_partial_replacement(client, tmp_path):
    workspace_id, sid = setup_session(client, tmp_path)
    path = settings_path(client, sid)
    assert json.loads(path.read_text()) == {}
    url = f"/sessions/{sid}/settings"
    initial = client.get(url).json()
    assert initial["overrides"] == {}
    assert initial["effective"] == client.get(f"/workspaces/{workspace_id}/settings").json()
    value = {"agent": {"max_steps": 12}, "disabled_tools": ["read_files"]}
    assert client.put(url, json=value).status_code == 200
    saved = client.get(url).json()
    assert saved["overrides"] == value
    assert saved["effective"]["agent"]["max_steps"] == 12
    assert saved["effective"]["agent"]["max_run_seconds"] == initial["effective"]["agent"]["max_run_seconds"]
    assert saved["effective"]["disabled_tools"] == ["read_files"]
    assert client.put(url, json={"agent": {"max_run_seconds": 9.5}}).json() == {"agent": {"max_run_seconds": 9.5}}
    assert client.put(url, json={}).json() == {}
    assert client.get(url).json() == initial
    # GET resolves current defaults, not a copy frozen at session creation.
    changed = initial["effective"] | {"agent": {"max_steps": 8, "max_run_seconds": 22.5}}
    assert client.put(f"/workspaces/{workspace_id}/settings", json=changed).status_code == 200
    assert client.get(url).json() == {"overrides": {}, "effective": changed}
    assert json.loads(path.read_text()) == {}


def test_session_settings_do_not_change_workspace_or_other_session(client, tmp_path):
    workspace_id, first = setup_session(client, tmp_path)
    second_response = client.post("/sessions", json={"workspace_id": workspace_id})
    assert second_response.status_code == 201
    second = second_response.json()["id"]
    value = {"agent": {"max_steps": 4}}
    assert client.put(f"/sessions/{first}/settings", json=value).status_code == 200
    assert client.get(f"/sessions/{second}/settings").json()["overrides"] == {}
    assert client.get(f"/workspaces/{workspace_id}/settings").status_code == 200
    assert client.get(f"/workspaces/{workspace_id}/settings").json()["agent"]["max_steps"] != 4


@pytest.mark.parametrize("value", [
    {"agent": None}, {"agent": {"max_steps": None}}, {"agent": {"max_steps": 0}},
    {"agent": {"max_steps": True}}, {"agent": {"max_run_seconds": 0}},
    {"agent": {"max_run_seconds": "Infinity"}}, {"disabled_tools": None},
    {"disabled_tools": ["not_a_real_tool"]}, {"tool_approval": None},
    {"tool_approval": {"mode": "bad", "tools": []}},
    {"tool_approval": {"mode": "always", "tools": ["not_a_real_tool"]}},
    {"unknown": True}, {"agent": {"unknown": 3}},
])
def test_invalid_settings_rejected(client, tmp_path, value):
    _, sid = setup_session(client, tmp_path)
    assert client.put(f"/sessions/{sid}/settings", json=value).status_code == 422


def test_unknown_and_legacy_missing_file(client, tmp_path):
    assert client.get("/sessions/unknown/settings").status_code == 404
    _, sid = setup_session(client, tmp_path)
    settings_path(client, sid).unlink()
    response = client.get(f"/sessions/{sid}/settings")
    assert response.status_code == 200
    assert response.json()["overrides"] == {}
    assert "agent" in response.json()["effective"]


def test_settings_symlink_and_cross_origin_put_denied(client, tmp_path):
    _, sid = setup_session(client, tmp_path)
    path = settings_path(client, sid)
    target = tmp_path / "outside.json"
    target.write_text('{"safe": true}')
    path.unlink()
    path.symlink_to(target)
    assert client.get(f"/sessions/{sid}/settings").status_code >= 400
    assert client.put(f"/sessions/{sid}/settings", json={}).status_code >= 400
    assert target.read_text() == '{"safe": true}'
    path.unlink()
    response = client.put(f"/sessions/{sid}/settings", json={}, headers={"Origin": "https://evil.example"})
    assert response.status_code == 403


def test_effective_overrides_and_reset_inherit_latest_workspace(client, tmp_path):
    from harness.settings.session import SessionSettingsStore
    from harness.settings.workspace import WorkspaceSettings

    _, sid = setup_session(client, tmp_path)
    url = f"/sessions/{sid}/settings"
    value = {"agent": {"max_steps": 4}, "disabled_tools": [],
             "tool_approval": {"mode": "never", "tools": []}}
    assert client.put(url, json=value).json() == value
    store = SessionSettingsStore(client.app.state.sessions.data_root)
    transcript = client.app.state.sessions.open_transcript(sid)
    defaults = WorkspaceSettings.model_validate({
        "agent": {"max_steps": 20, "max_run_seconds": 30.5},
        "disabled_tools": ["read_files"], "tool_approval": {"mode": "always"},
    })
    effective = store.load(transcript).effective(defaults)
    assert effective.agent.max_steps == 4
    assert effective.agent.max_run_seconds == 30.5
    assert effective.disabled_tools == []
    assert effective.tool_approval.mode == "never"
    assert client.put(url, json={}).json() == {}
    assert store.load(transcript).effective(defaults) == defaults


@pytest.mark.parametrize("endpoint", ["messages", "compact"])
def test_execution_uses_session_overrides(client, tmp_path, monkeypatch, endpoint):
    from types import SimpleNamespace

    _, sid = setup_session(client, tmp_path)
    value = {"agent": {"max_steps": 3, "max_run_seconds": 7.5},
             "disabled_tools": ["read_files"], "tool_approval": {"mode": "never"}}
    assert client.put(f"/sessions/{sid}/settings", json=value).status_code == 200
    captured = {}

    def advance(session, **kwargs):
        captured["approval"] = kwargs.get("approve_tool")

    runtime = SimpleNamespace(
        advance=advance, compact_session=lambda *args, **kwargs: None,
        last_run_usage=None, wait_for_idle=lambda: None, is_idle=lambda: True,
    )

    def build(session, **kwargs):
        captured.update(kwargs)
        return runtime, SimpleNamespace(close=lambda: None), None

    monkeypatch.setattr("harness.api.services.session_execution.build_runtime_for_session", build)
    response = client.post(f"/sessions/{sid}/{endpoint}",
                           **({"json": {"content": "hello"}} if endpoint == "messages" else {}))
    assert response.status_code == (200 if endpoint == "messages" else 422)
    assert captured["max_steps"] == 3
    assert captured["max_run_seconds"] == 7.5
    assert captured["disabled_tools"] == ("read_files",)
    if endpoint == "messages":
        assert "event: done" in response.text
        assert captured["approval"] is None
