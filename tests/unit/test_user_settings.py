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


def test_settings_api_validates_and_restricts_writes(settings_file):
    with TestClient(create_app(), base_url="http://127.0.0.1", client=("127.0.0.1", 1234)) as client:
        assert client.get("/settings").json()["agent"]["max_steps"] == 20
        body = {"agent": {"max_steps": 4, "max_run_seconds": 60}}
        assert client.put("/settings", json=body, headers={"Origin": "https://example.com"}).status_code == 403
        assert client.put("/settings", json={"agent": {"max_steps": 0}}).status_code == 422
        assert client.put("/settings", json=body).status_code == 200
        assert client.get("/settings").json() == body


def test_message_payload_does_not_accept_limits():
    from pydantic import ValidationError

    for field in ("max_steps", "max_run_seconds"):
        with pytest.raises(ValidationError):
            CreateMessageRequest.model_validate({"content": "Hello", field: 2})


def test_turn_uses_saved_limits(settings_file, monkeypatch, sample_workspace):
    SettingsStore().save(HarnessSettings(agent=AgentSettings(max_steps=3, max_run_seconds=45)))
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
    with TestClient(create_app()) as client:
        session_id = client.post("/sessions", json={"provider": "deepseek", "model": DEFAULT_MODEL, "workspace_path": str(sample_workspace)}).json()["id"]
        response = client.post(f"/sessions/{session_id}/messages", json={"content": "Hello"})
        assert response.status_code == 200
        assert captured == [(3, 45)]
        assert client.post(f"/sessions/{session_id}/messages", json={"content": "Hello", "max_steps": 1}).status_code == 422


def test_store_honors_custom_path(tmp_path):
    path = tmp_path / "custom" / "settings.json"
    store = SettingsStore(path)
    store.save(HarnessSettings(agent=AgentSettings(max_steps=8)))
    assert store.path == path
    assert store.load().agent.max_steps == 8
