import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Event
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient

import harness.settings.workspace as workspace_settings
from harness.api.app import create_app
from harness.enums import RoleEnum
from harness.providers import DEFAULT_MODEL
from harness.providers.adapters.chat_completion import ChatCompletionAdapter
from harness.runtime import AgentRuntime
from harness.session_events import TranscriptStore
from harness.settings.workspace import WorkspaceSettings, WorkspaceSettingsError, WorkspaceSettingsStore
from harness.tools import ToolRegistry, apply_patch, from_workspace
from harness.types import Message, ToolCall


@pytest.fixture
def storage(tmp_path):
    workspace = tmp_path / "project"
    workspace.mkdir()
    transcripts = TranscriptStore(tmp_path / "data")
    directory = transcripts.session_path(workspace_root=workspace, session_id="s").parents[2]
    return workspace, transcripts, directory


def test_missing_settings_are_defaults_without_creating_data(storage):
    workspace, transcripts, _ = storage
    assert WorkspaceSettingsStore(transcripts.data_root).load(workspace) == WorkspaceSettings()
    assert not transcripts.data_root.exists()


def test_settings_share_transcript_namespace_and_round_trip_through_alias(storage):
    workspace, transcripts, directory = storage
    alias = workspace.with_name("alias")
    alias.symlink_to(workspace, target_is_directory=True)
    other = workspace.with_name("other")
    other.mkdir()
    settings = WorkspaceSettings(disabled_tools=["git_log", "retired-tool", "apply_patch", "git_log"])
    assert settings.disabled_tools == ["apply_patch", "git_log", "retired-tool"]

    WorkspaceSettingsStore(transcripts.data_root).save(alias, settings)
    reopened = WorkspaceSettingsStore(transcripts.data_root)
    assert reopened.load(workspace) == settings
    assert reopened.load(other) == WorkspaceSettings()
    assert json.loads((directory / "settings.json").read_text()) == settings.model_dump()
    assert list(workspace.iterdir()) == []
    assert list(directory.glob(".settings-*")) == []


@pytest.mark.parametrize("content", [
    b"not JSON", b"\xff", b"{}", b"[]", b'{"disabled_tools": null}', b'{"disabled_tools": "git_log"}',
    b'{"disabled_tools": [42]}', b'{"disabled_tools": [" git_log"]}',
    b'{"disabled_tools": [], "unexpected": true}',
])
def test_invalid_settings_do_not_fall_back_to_defaults(storage, content):
    workspace, transcripts, directory = storage
    directory.mkdir(parents=True)
    (directory / "settings.json").write_bytes(content)
    with pytest.raises(WorkspaceSettingsError):
        WorkspaceSettingsStore(transcripts.data_root).load(workspace)


def test_unreadable_settings_do_not_fall_back_to_defaults(storage, monkeypatch):
    workspace, transcripts, directory = storage
    store = WorkspaceSettingsStore(transcripts.data_root)
    store.save(workspace, WorkspaceSettings(disabled_tools=["apply_patch"]))
    original = workspace_settings.os.open

    def deny_settings(path, *args, **kwargs):
        if Path(path) == directory / "settings.json":
            raise PermissionError("unreadable settings")
        return original(path, *args, **kwargs)

    monkeypatch.setattr(workspace_settings.os, "open", deny_settings)
    with pytest.raises(WorkspaceSettingsError, match="Could not read workspace settings"):
        store.load(workspace)


def test_save_validates_mutated_policy_and_preserves_existing_file(storage):
    workspace, transcripts, _ = storage
    store = WorkspaceSettingsStore(transcripts.data_root)
    policy = WorkspaceSettings(disabled_tools=["apply_patch"])
    store.save(workspace, policy)
    policy.disabled_tools.append("")
    with pytest.raises(WorkspaceSettingsError, match="Invalid workspace settings"):
        store.save(workspace, policy)
    assert store.load(workspace).disabled_tools == ["apply_patch"]


def test_failed_atomic_replace_preserves_old_settings_and_cleans_up(storage, monkeypatch):
    workspace, transcripts, directory = storage
    store = WorkspaceSettingsStore(transcripts.data_root)
    store.save(workspace, WorkspaceSettings(disabled_tools=["apply_patch"]))

    def fail_replace(self, target):
        raise OSError("cannot replace")

    monkeypatch.setattr(Path, "replace", fail_replace)
    with pytest.raises(WorkspaceSettingsError, match="Could not save workspace settings"):
        store.save(workspace, WorkspaceSettings())
    assert store.load(workspace).disabled_tools == ["apply_patch"]
    assert list(directory.glob(".settings-*")) == []


@pytest.mark.parametrize("component", ["data_root", "workspaces", "workspace_id", "settings_file"])
@pytest.mark.parametrize("dangling", [False, True])
def test_unsafe_symlink_is_never_read_or_written(storage, tmp_path, component, dangling):
    workspace, transcripts, directory = storage
    path = {
        "data_root": transcripts.data_root,
        "workspaces": directory.parent,
        "workspace_id": directory,
        "settings_file": directory / "settings.json",
    }[component]
    path.parent.mkdir(parents=True, exist_ok=True)
    target = tmp_path / "outside"
    if not dangling:
        if component == "settings_file":
            target.write_text('{"disabled_tools": ["git_log"]}')
        else:
            external_file = target / (directory / "settings.json").relative_to(path)
            external_file.parent.mkdir(parents=True)
            external_file.write_text('{"disabled_tools": ["git_log"]}')
    path.symlink_to(target, target_is_directory=component != "settings_file")
    store = WorkspaceSettingsStore(transcripts.data_root)
    with pytest.raises(WorkspaceSettingsError, match="Unsafe"):
        store.load(workspace)
    with pytest.raises(WorkspaceSettingsError, match="Unsafe"):
        store.save(workspace, WorkspaceSettings(disabled_tools=["apply_patch"]))
    assert path.is_symlink()
    if dangling:
        assert not target.exists()
    else:
        stored = target if component == "settings_file" else external_file
        assert json.loads(stored.read_text())["disabled_tools"] == ["git_log"]


def test_store_rejects_non_directory_and_missing_workspace(storage):
    workspace, transcripts, _ = storage
    file = workspace / "not-a-directory"
    file.touch()
    store = WorkspaceSettingsStore(transcripts.data_root)
    for invalid in (file, workspace / "missing"):
        with pytest.raises(WorkspaceSettingsError):
            store.load(invalid)
        with pytest.raises(WorkspaceSettingsError):
            store.save(invalid, WorkspaceSettings())
    assert not transcripts.data_root.exists()


def test_store_rejects_app_data_inside_workspace(storage):
    workspace, _, _ = storage
    store = WorkspaceSettingsStore(workspace / "data")
    with pytest.raises(WorkspaceSettingsError, match="outside"):
        store.load(workspace)
    with pytest.raises(WorkspaceSettingsError, match="outside"):
        store.save(workspace, WorkspaceSettings())
    assert not store.data_root.exists()


def test_history_delete_during_settings_write_preserves_pending_replacement(storage, monkeypatch):
    workspace, transcripts, directory = storage
    transcripts.open_session(workspace_root=workspace, session_id="s")
    fsync = workspace_settings.os.fsync

    def delete_while_temp_file_exists(fd):
        assert list(directory.glob(".settings-*"))
        transcripts.delete_workspace(workspace)
        fsync(fd)

    monkeypatch.setattr(workspace_settings.os, "fsync", delete_while_temp_file_exists)
    store = WorkspaceSettingsStore(transcripts.data_root)
    store.save(workspace, WorkspaceSettings(disabled_tools=["apply_patch"]))
    assert store.load(workspace).disabled_tools == ["apply_patch"]
    assert sorted(path.name for path in directory.iterdir()) == ["settings.json"]


def test_save_retries_when_history_delete_removes_empty_directory(storage, monkeypatch):
    workspace, transcripts, directory = storage
    transcripts.open_session(workspace_root=workspace, session_id="s")
    create_temp = workspace_settings.NamedTemporaryFile

    def delete_before_creating_temp(*args, **kwargs):
        transcripts.delete_workspace(workspace)
        assert not directory.exists()
        monkeypatch.setattr(workspace_settings, "NamedTemporaryFile", create_temp)
        return create_temp(*args, **kwargs)

    monkeypatch.setattr(workspace_settings, "NamedTemporaryFile", delete_before_creating_temp)
    store = WorkspaceSettingsStore(transcripts.data_root)
    store.save(workspace, WorkspaceSettings(disabled_tools=["apply_patch"]))
    assert store.load(workspace).disabled_tools == ["apply_patch"]


def test_registry_skips_disabled_handler_and_respects_availability(tmp_path, monkeypatch):
    make_handler = Mock()
    monkeypatch.setattr(apply_patch, "make_apply_patch", make_handler)
    catalog = ToolRegistry.builtin_tool_names()
    assert {"apply_patch", "git_diff"} <= catalog
    registry = from_workspace(tmp_path, allow_edits=True, disabled_tools=["apply_patch", "retired_tool"])
    assert {spec.name for spec in registry.specs()} == catalog - {"apply_patch"}
    assert registry.execute(ToolCall(id="edit", name="apply_patch")).error_code == "unknown_tool"
    make_handler.assert_not_called()

    registry = ToolRegistry.from_workspace(tmp_path, git_enabled=False, disabled_tools={"read_files"})
    assert {spec.name for spec in registry.specs()} == {"glob_files", "list_files", "search_files"}
    assert from_workspace(disabled_tools=catalog).specs() == []


def _local_client():
    return TestClient(create_app(), base_url="http://127.0.0.1", client=("127.0.0.1", 1234))


def test_settings_api_validation_and_persistence(tmp_path, sample_workspace):
    url = "/workspaces/settings"
    params = {"path": str(sample_workspace)}
    other_workspace = tmp_path / "other"
    other_workspace.mkdir()
    defaults = {"disabled_tools": [], "tool_approval": {"mode": "never", "tools": []}}
    with _local_client() as client:
        assert client.get(url, params=params).json() == defaults
        for payload in (
            {"disabled_tools": ["unknown"]}, {"disabled_tools": "apply_patch"},
            {"tool_approval": {"mode": "selected", "tools": ["unknown"]}},
            {"tool_approval": {"mode": "never", "tools": ["apply_patch"]}},
            {"tool_approval": {"mode": "invalid", "tools": []}},
        ):
            assert client.put(url, params=params, json=payload).status_code == 422
        policy = {"disabled_tools": ["git_log", "apply_patch", "git_log"],
                  "tool_approval": {"mode": "selected", "tools": ["git_diff", "git_diff"]}}
        assert client.put(url, params=params, json=policy, headers={"origin": "https://example.com"}).status_code == 403
        assert client.put(url, params=params, json=policy).json() == {
            "disabled_tools": ["apply_patch", "git_log"],
            "tool_approval": {"mode": "selected", "tools": ["git_diff"]},
        }
    with _local_client() as client:
        stored = {"disabled_tools": ["apply_patch", "git_log"],
                  "tool_approval": {"mode": "selected", "tools": ["git_diff"]}}
        assert client.get(url, params=params).json() == stored
        assert client.get(url, params={"path": str(other_workspace)}).json() == defaults
        assert client.put(url, params=params, json={"disabled_tools": []}).json() == defaults


def _create_chat(client, workspace):
    response = client.post("/sessions", json={
        "provider": "deepseek", "model": DEFAULT_MODEL, "workspace_path": str(workspace),
    })
    assert response.status_code == 201
    return f"/sessions/{response.json()['id']}"


def test_next_run_filters_advertising_and_execution_for_all_workspace_chats(tmp_path, sample_workspace, monkeypatch):
    started, resume = Event(), Event()
    other_workspace = tmp_path / "other"
    other_workspace.mkdir()
    patch = "--- /dev/null\n+++ b/created.txt\n@@ -0,0 +1 @@\n+test\n"
    advertised = {}

    def generate(adapter, messages, *, on_token=None):
        if messages[-1].role == RoleEnum.TOOL:
            return Message(role=RoleEnum.ASSISTANT, content="Finished")
        prompt = messages[-1].content
        request = adapter._request(messages, adapter.model)
        advertised[prompt] = {item["function"]["name"] for item in request["tools"]}
        if prompt == "active":
            started.set()
            assert resume.wait(timeout=5)
            # The adapter still sees the same registry after the policy edit.
            assert "apply_patch" in {spec.name for spec in adapter.registry.specs()}
        if prompt == "disabled":
            return Message(role=RoleEnum.ASSISTANT, tool_calls=[
                ToolCall(id="planned-edit", name="apply_patch", arguments={"patch": patch}),
            ])
        return Message(role=RoleEnum.ASSISTANT, content="Finished")

    monkeypatch.setattr(ChatCompletionAdapter, "generate", generate)
    params = {"path": str(sample_workspace)}
    with _local_client() as client, ThreadPoolExecutor(max_workers=1) as pool:
        first = _create_chat(client, sample_workspace)
        second = _create_chat(client, sample_workspace)
        other = _create_chat(client, other_workspace)
        active = pool.submit(client.post, f"{first}/messages", json={"content": "active"})
        try:
            assert started.wait(timeout=5)
            assert client.put("/workspaces/settings", params=params, json={"disabled_tools": ["apply_patch"]}).status_code == 200
        finally:
            resume.set()
        assert "event: done" in active.result(timeout=5).text
        denied = client.post(f"{first}/messages", json={"content": "disabled"})
        assert denied.status_code == 200
        assert '"error_code": "unknown_tool"' in denied.text
        assert not (sample_workspace / "created.txt").exists()
        assert client.post(f"{second}/messages", json={"content": "second"}).status_code == 200
        assert client.post(f"{other}/messages", json={"content": "other"}).status_code == 200
        assert client.put("/workspaces/settings", params=params, json={"disabled_tools": []}).status_code == 200
        assert client.post(f"{first}/messages", json={"content": "reset"}).status_code == 200

    assert {prompt for prompt, names in advertised.items() if "apply_patch" in names} == {"active", "other", "reset"}
    assert {"disabled", "second"} <= advertised.keys()


def test_compaction_uses_policy_and_invalid_settings_fail_run_setup(sample_workspace, monkeypatch):
    compaction = []

    def compact(runtime, session, *, on_event):
        compaction.append({spec.name for spec in runtime.registry.specs()})
        return None

    monkeypatch.setattr(AgentRuntime, "compact_session", compact)
    app = create_app()
    with TestClient(app) as client:
        chat = _create_chat(client, sample_workspace)
        path = app.state.sessions.open_transcript(chat.rsplit("/", 1)[1]).path.parents[2] / "settings.json"
        path.write_text('{"disabled_tools": ["apply_patch"]}')
        assert client.post(f"{chat}/compact").status_code == 422  # No eligible history.
        assert len(compaction) == 1 and "apply_patch" not in compaction[0]
        path.write_text("not JSON")
        for endpoint, kwargs in (("messages", {"json": {"content": "Start"}}), ("compact", {})):
            response = client.post(f"{chat}/{endpoint}", **kwargs)
            assert response.status_code == 500
            assert "Invalid workspace settings" in response.json()["detail"]
        path.unlink()
        assert client.post(f"{chat}/compact").status_code == 422  # Neither failure left the run reserved.
        assert "apply_patch" in compaction[-1]
