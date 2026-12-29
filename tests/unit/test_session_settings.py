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
    {"compaction_threshold_ratio": None}, {"compaction_threshold_ratio": 0},
    {"compaction_threshold_ratio": 1.1}, {"compaction_threshold_ratio": True},
    {"tail_preservation_ratio": None}, {"tail_preservation_ratio": -0.1},
    {"tail_preservation_ratio": 1}, {"tail_preservation_ratio": True},
    {"max_tool_output_chars": None}, {"max_tool_output_chars": 255},
    {"max_tool_output_chars": 0}, {"max_tool_output_chars": True},
    {"max_tool_output_chars": 256.0}, {"max_tool_output_chars": "256"},
    {"hot_tail_messages": None}, {"hot_tail_messages": -1},
    {"hot_tail_messages": True}, {"hot_tail_messages": 2.0},
    {"hot_tail_messages": "4"},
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
             "disabled_tools": ["read_files"], "tool_approval": {"mode": "never"},
             "provider": "openrouter", "model": "example/model:free"}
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
        captured["selection"] = (session.provider, session.model)
        return runtime, SimpleNamespace(close=lambda: None), None

    monkeypatch.setattr("harness.api.services.session_execution.build_runtime_for_session", build)
    response = client.post(f"/sessions/{sid}/{endpoint}",
                           **({"json": {"content": "hello"}} if endpoint == "messages" else {}))
    assert response.status_code == (200 if endpoint == "messages" else 422)
    assert captured["selection"] == ("openrouter", "example/model:free")
    assert captured["max_steps"] == 3
    assert captured["max_run_seconds"] == 7.5
    assert captured["disabled_tools"] == ("read_files",)
    if endpoint == "messages":
        assert "event: done" in response.text
        assert captured["approval"] is None
        records = [json.loads(line) for line in client.app.state.sessions.open_transcript(sid).path.read_text().splitlines()]
        started = next(record for record in records if record["type"] == "run_started")
        assert (started["payload"]["provider"], started["payload"]["model"]) == (
            "openrouter", "example/model:free",
        )


def test_model_selection_is_saved_in_settings_and_cleared_by_replacement(client, tmp_path):
    from harness.settings.session import SessionSettingsStore

    _, sid = setup_session(client, tmp_path)
    url = f"/sessions/{sid}/settings"
    response = client.put(url, json={"provider": "openrouter", "model": "example/model:free"})
    assert response.status_code == 200, response.text
    assert response.json() == {
        "provider": "openrouter",
        "model": "example/model:free",
        "context_window": 32768,
        "max_output_tokens": 4096,
    }
    transcript = client.app.state.sessions.open_transcript(sid)
    saved = SessionSettingsStore(client.app.state.sessions.data_root).load(transcript)
    assert (saved.provider, saved.model) == ("openrouter", "example/model:free")
    assert client.put(url, json={}).json() == {}
    assert SessionSettingsStore(client.app.state.sessions.data_root).load(transcript).provider is None
    records = [json.loads(line) for line in transcript.path.read_text().splitlines()]
    selections = [record["payload"] for record in records if record["type"] == "session_updated"]
    assert any(item.get("provider") == "openrouter" and item.get("model") == "example/model:free" for item in selections)
    assert any(item.get("provider") is None and item.get("model") is None for item in selections)
    current = client.get(f"/sessions/{sid}").json()
    assert (current["provider"], current["model"]) == (None, None)


def test_model_and_provider_must_be_selected_together(client, tmp_path):
    _, sid = setup_session(client, tmp_path)
    url = f"/sessions/{sid}/settings"
    assert client.put(url, json={"model": "example/model:free"}).status_code == 422
    assert client.put(url, json={"provider": "openrouter"}).status_code == 422


def test_run_requires_saved_selection(client, tmp_path):
    _, sid = setup_session(client, tmp_path)
    response = client.post(f"/sessions/{sid}/messages", json={"content": "hello"})
    assert response.status_code == 422


@pytest.mark.parametrize("selection", [
    {"provider": "deepseek"},
    {"model": "deepseek-v4-pro"},
    {"provider": "deepseek", "model": "deepseek-v4-pro"},
])
def test_message_rejects_provider_and_model_fields(client, tmp_path, selection):
    _, sid = setup_session(client, tmp_path)
    saved = {"provider": "openrouter", "model": "example/model:free"}
    put_response = client.put(f"/sessions/{sid}/settings", json=saved)
    assert put_response.status_code == 200
    expected_overrides = put_response.json()
    transcript = client.app.state.sessions.open_transcript(sid).path
    before = transcript.read_bytes()

    response = client.post(f"/sessions/{sid}/messages", json={"content": "hello", **selection})

    assert response.status_code == 422
    assert {tuple(error["loc"]) for error in response.json()["detail"]} == {
        ("body", field) for field in selection
    }
    assert all(error["type"] == "extra_forbidden" for error in response.json()["detail"])
    assert client.get(f"/sessions/{sid}/settings").json()["overrides"] == expected_overrides
    assert transcript.read_bytes() == before


def test_settings_put_rejected_while_run_is_active(client, tmp_path):
    _, sid = setup_session(client, tmp_path)
    assert client.app.state.sessions.reserve_run_if_free(sid)
    response = client.put(f"/sessions/{sid}/settings", json={
        "provider": "openrouter", "model": "example/model:free",
    })
    client.app.state.sessions.release_run(sid)
    assert response.status_code == 409
    assert client.get(f"/sessions/{sid}/settings").json()["overrides"] == {}


def test_put_settings_persists_fetched_limits_and_respects_explicit_overrides(client, tmp_path, monkeypatch):
    from harness.api.services.providers import ProviderService
    from harness.providers import model_metadata
    from harness.settings.session import SessionSettingsStore

    monkeypatch.setattr(model_metadata, "CATALOG_LIMITS", {})
    monkeypatch.setattr(
        ProviderService,
        "_fetch_models",
        staticmethod(lambda base_url, path, api_key: [
            {
                "id": "openai/gpt-4o-mini",
                "context_length": 128000,
                "top_provider": {"max_completion_tokens": 16384},
            }
        ]),
    )
    _, sid = setup_session(client, tmp_path)
    url = f"/sessions/{sid}/settings"

    response = client.put(url, json={"provider": "openrouter", "model": "openai/gpt-4o-mini"})
    assert response.status_code == 200, response.text
    assert response.json() == {
        "provider": "openrouter",
        "model": "openai/gpt-4o-mini",
        "context_window": 128000,
        "max_output_tokens": 16384,
    }

    # Explicit limits are preserved rather than overwritten by catalog limits.
    explicit = client.put(url, json={
        "provider": "openrouter",
        "model": "openai/gpt-4o-mini",
        "context_window": 65536,
        "max_output_tokens": 8192,
    })
    assert explicit.status_code == 200, explicit.text
    assert explicit.json() == {
        "provider": "openrouter",
        "model": "openai/gpt-4o-mini",
        "context_window": 65536,
        "max_output_tokens": 8192,
    }

    # Legacy settings.json without context_window/max_output_tokens still loads cleanly.
    path = settings_path(client, sid)
    path.write_text(json.dumps({"provider": "openrouter", "model": "openai/gpt-4o-mini"}) + "\n")
    loaded = SessionSettingsStore(client.app.state.sessions.data_root).load(
        client.app.state.sessions.open_transcript(sid)
    )
    assert loaded.provider == "openrouter"
    assert loaded.model == "openai/gpt-4o-mini"
    assert loaded.context_window is None
    assert loaded.max_output_tokens is None


def test_session_compaction_ratios_inherit_and_override(client, tmp_path):
    workspace_id, sid = setup_session(client, tmp_path)
    workspace_url = f"/workspaces/{workspace_id}/settings"
    session_url = f"/sessions/{sid}/settings"

    ws_payload = {
        "compaction_threshold_ratio": 0.7,
        "tail_preservation_ratio": 0.15,
    }
    assert client.put(workspace_url, json=ws_payload).status_code == 200

    initial = client.get(session_url).json()
    assert initial["overrides"] == {}
    assert initial["effective"]["compaction_threshold_ratio"] == 0.7
    assert initial["effective"]["tail_preservation_ratio"] == 0.15

    # Override only compaction_threshold_ratio; tail_preservation_ratio still inherits.
    put_one = client.put(session_url, json={"compaction_threshold_ratio": 1.0})
    assert put_one.status_code == 200
    assert put_one.json() == {"compaction_threshold_ratio": 1.0}
    after_one = client.get(session_url).json()
    assert after_one["overrides"] == {"compaction_threshold_ratio": 1.0}
    assert after_one["effective"]["compaction_threshold_ratio"] == 1.0
    assert after_one["effective"]["tail_preservation_ratio"] == 0.15

    # Override both, including tail_preservation_ratio=0.0 boundary.
    put_both = client.put(
        session_url,
        json={"compaction_threshold_ratio": 0.65, "tail_preservation_ratio": 0.0},
    )
    assert put_both.status_code == 200
    assert put_both.json() == {"compaction_threshold_ratio": 0.65, "tail_preservation_ratio": 0.0}
    after_both = client.get(session_url).json()
    assert after_both["overrides"] == {"compaction_threshold_ratio": 0.65, "tail_preservation_ratio": 0.0}
    assert after_both["effective"]["compaction_threshold_ratio"] == 0.65
    assert after_both["effective"]["tail_preservation_ratio"] == 0.0

    # Clearing overrides restores workspace inheritance.
    assert client.put(session_url, json={}).json() == {}
    reset = client.get(session_url).json()
    assert reset["overrides"] == {}
    assert reset["effective"]["compaction_threshold_ratio"] == 0.7
    assert reset["effective"]["tail_preservation_ratio"] == 0.15


def test_session_max_tool_output_chars_inherit_and_override(client, tmp_path):
    workspace_id, sid = setup_session(client, tmp_path)
    workspace_url = f"/workspaces/{workspace_id}/settings"
    session_url = f"/sessions/{sid}/settings"

    assert client.put(workspace_url, json={"max_tool_output_chars": 4000}).status_code == 200

    initial = client.get(session_url).json()
    assert initial["overrides"] == {}
    assert initial["effective"]["max_tool_output_chars"] == 4000

    # Override with exact minimum boundary (256).
    put_override = client.put(session_url, json={"max_tool_output_chars": 256})
    assert put_override.status_code == 200
    assert put_override.json() == {"max_tool_output_chars": 256}
    after_override = client.get(session_url).json()
    assert after_override["overrides"] == {"max_tool_output_chars": 256}
    assert after_override["effective"]["max_tool_output_chars"] == 256

    # Clearing overrides restores workspace inheritance.
    assert client.put(session_url, json={}).json() == {}
    reset = client.get(session_url).json()
    assert reset["overrides"] == {}
    assert reset["effective"]["max_tool_output_chars"] == 4000


def test_session_hot_tail_messages_inherit_and_override(client, tmp_path):
    workspace_id, sid = setup_session(client, tmp_path)
    workspace_url = f"/workspaces/{workspace_id}/settings"
    session_url = f"/sessions/{sid}/settings"

    assert client.put(workspace_url, json={"hot_tail_messages": 6}).status_code == 200

    initial = client.get(session_url).json()
    assert initial["overrides"] == {}
    assert initial["effective"]["hot_tail_messages"] == 6

    # Override with exact minimum boundary (0).
    put_override = client.put(session_url, json={"hot_tail_messages": 0})
    assert put_override.status_code == 200
    assert put_override.json() == {"hot_tail_messages": 0}
    after_override = client.get(session_url).json()
    assert after_override["overrides"] == {"hot_tail_messages": 0}
    assert after_override["effective"]["hot_tail_messages"] == 0

    # Clearing overrides restores workspace inheritance.
    assert client.put(session_url, json={}).json() == {}
    reset = client.get(session_url).json()
    assert reset["overrides"] == {}
    assert reset["effective"]["hot_tail_messages"] == 6
