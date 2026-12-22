from harness.settings.workspace import WorkspaceSettingsStore
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from harness.api.app import create_app
from harness.providers import DEFAULT_MODEL
from harness.api.schemas.sessions import CreateMessageRequest
from harness.enums import RoleEnum
from harness.runtime import AgentRuntime
from harness.settings import AgentSettings, HarnessSettings, SettingsError, SettingsStore
from harness.tools import ToolRegistry
from harness.types import Message


@pytest.fixture
def settings_file(tmp_path, monkeypatch):
    path = tmp_path / ".harness" / "settings.json"
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    return path


def test_defaults_and_persistence(settings_file):
    store = SettingsStore()
    assert store.load() == HarnessSettings()
    settings = HarnessSettings(agent=AgentSettings(max_steps=7, max_run_seconds=42.5))
    store.save(settings)
    assert store.load() == settings
    assert json.loads(settings_file.read_text())["agent"]["max_steps"] == 7
    settings_file.write_text('{"agent": {"max_steps": 0}}')
    with pytest.raises(SettingsError, match="Invalid settings"):
        store.load()


def test_global_settings_route_removed():
    with TestClient(create_app()) as client:
        assert client.get("/settings").status_code == 404
        assert client.put("/settings", json={}).status_code == 404


def test_message_payload_does_not_accept_limits():
    from pydantic import ValidationError

    for field in ("max_steps", "max_run_seconds"):
        with pytest.raises(ValidationError):
            CreateMessageRequest.model_validate({"content": "Hello", field: 2})


def test_turn_uses_saved_limits(settings_file, monkeypatch, sample_workspace, tmp_path):
    # A corrupt legacy global settings file must not affect runs.
    settings_file.parent.mkdir(parents=True)
    settings_file.write_text('invalid json')
    other_workspace = tmp_path / "other-workspace"
    other_workspace.mkdir()
    captured = []

    class Model:
        def generate(self, messages, *, on_token=None):
            return Message(role=RoleEnum.ASSISTANT, content="Done")

    def build(session, *, max_steps, max_run_seconds, **kwargs):
        captured.append((max_steps, max_run_seconds))
        model = Model()
        registry = ToolRegistry()
        return AgentRuntime(model, registry, max_steps=max_steps, max_run_seconds=max_run_seconds), model, registry

    monkeypatch.setattr("harness.api.services.session_execution.build_runtime_for_session", build)
    with TestClient(create_app(), base_url="http://127.0.0.1", client=("127.0.0.1", 1234)) as client:
        def register(workspace):
            response = client.post("/workspaces", json={"path": str(workspace)})
            assert response.status_code == 200
            sid = response.json()["id"]
            assert client.patch(f"/sessions/{sid}", json={"provider": "deepseek", "model": DEFAULT_MODEL}).status_code == 200
            return sid

        def set_limits(workspace_id, steps, seconds):
            url = f"/workspaces/{workspace_id}/settings"
            settings = client.get(url).json()
            settings["agent"] = {"max_steps": steps, "max_run_seconds": seconds}
            assert client.put(url, json=settings).status_code == 200

        def create_session(workspace):
            response = client.post("/sessions", json={"workspace_id": WorkspaceSettingsStore(client.app.state.sessions.data_root).register(workspace)[0]})
            assert response.status_code == 201
            sid = response.json()["id"]
            assert client.patch(f"/sessions/{sid}", json={"provider": "deepseek", "model": DEFAULT_MODEL}).status_code == 200
            return sid

        workspace_id = register(sample_workspace)
        other_workspace_id = register(other_workspace)
        set_limits(workspace_id, 3, 45)
        set_limits(other_workspace_id, 7, 80)
        session_id = create_session(sample_workspace)
        other_id = create_session(other_workspace)
        assert client.post(f"/sessions/{session_id}/messages", json={"content": "Hello"}).status_code == 200
        assert client.post(f"/sessions/{other_id}/messages", json={"content": "Hello"}).status_code == 200
        set_limits(workspace_id, 5, 30)
        assert client.post(f"/sessions/{session_id}/messages", json={"content": "Again"}).status_code == 200
        assert captured == [(3, 45), (7, 80), (5, 30)]
        assert client.post(f"/sessions/{session_id}/messages", json={"content": "Hello", "max_steps": 1}).status_code == 422


def test_store_honors_custom_path(tmp_path):
    path = tmp_path / "custom" / "settings.json"
    store = SettingsStore(path)
    store.save(HarnessSettings(agent=AgentSettings(max_steps=8)))
    assert store.path == path
    assert store.load().agent.max_steps == 8
