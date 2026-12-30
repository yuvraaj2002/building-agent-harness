import json
import subprocess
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
from harness.session_events import TranscriptStore, workspace_id
from harness.settings.models import AgentSettings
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
    settings = WorkspaceSettingsStore(transcripts.data_root).load(workspace)
    assert settings == WorkspaceSettings()
    assert settings.tool_approval.mode == "never"
    assert settings.agent == AgentSettings()
    assert settings.max_tool_output_chars == 12_000
    assert settings.hot_tail_messages == 8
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
    b'{"disabled_tools": [], "unexpected": true}', b'{"disabled_tools": [], "agent": {"max_steps": 0}}',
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


def test_save_revalidates_mutated_agent_limits(storage):
    workspace, transcripts, _ = storage
    store = WorkspaceSettingsStore(transcripts.data_root)
    settings = WorkspaceSettings()
    store.save(workspace, settings)
    settings.agent.max_steps = 0
    with pytest.raises(WorkspaceSettingsError, match="Invalid workspace settings"):
        store.save(workspace, settings)
    assert store.load(workspace).agent == AgentSettings()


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
    with pytest.raises(WorkspaceSettingsError, match="Unsafe"):
        store.register(workspace)
    with pytest.raises(WorkspaceSettingsError, match="Unsafe"):
        store.load_by_id(workspace_id(workspace))
    with pytest.raises(WorkspaceSettingsError, match="Unsafe"):
        store.save_by_id(workspace_id(workspace), WorkspaceSettings())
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


def test_session_delete_during_settings_write_preserves_pending_replacement(storage, monkeypatch):
    workspace, transcripts, directory = storage
    transcript = transcripts.open_session(workspace_root=workspace, session_id="s")
    fsync = workspace_settings.os.fsync

    def delete_while_temp_file_exists(fd):
        assert list(directory.glob(".settings-*"))
        transcript.delete()
        fsync(fd)

    monkeypatch.setattr(workspace_settings.os, "fsync", delete_while_temp_file_exists)
    store = WorkspaceSettingsStore(transcripts.data_root)
    store.save(workspace, WorkspaceSettings(disabled_tools=["apply_patch"]))
    assert store.load(workspace).disabled_tools == ["apply_patch"]
    assert not transcript.path.parent.exists()
    assert (directory / "workspace.json").is_file()


def test_save_retries_when_workspace_delete_removes_directory_before_write(storage, monkeypatch):
    workspace, transcripts, directory = storage
    transcripts.open_session(workspace_root=workspace, session_id="s")
    create_temp = workspace_settings.NamedTemporaryFile

    def delete_before_creating_temp(*args, **kwargs):
        transcripts.delete_workspace(workspace_id(workspace))
        assert not directory.exists()
        monkeypatch.setattr(workspace_settings, "NamedTemporaryFile", create_temp)
        return create_temp(*args, **kwargs)

    monkeypatch.setattr(workspace_settings, "NamedTemporaryFile", delete_before_creating_temp)
    store = WorkspaceSettingsStore(transcripts.data_root)
    store.save(workspace, WorkspaceSettings(disabled_tools=["apply_patch"]))
    assert store.load(workspace).disabled_tools == ["apply_patch"]


def test_registration_publishes_complete_settings_without_overwriting_a_concurrent_edit(storage, monkeypatch):
    workspace, transcripts, directory = storage
    store = WorkspaceSettingsStore(transcripts.data_root)
    at_publish, resume = Event(), Event()
    link = workspace_settings.os.link

    def delay_first_publication(source, destination):
        if not at_publish.is_set():
            at_publish.set()
            assert resume.wait(timeout=5)
        return link(source, destination)

    monkeypatch.setattr(workspace_settings.os, "link", delay_first_publication)
    with ThreadPoolExecutor(max_workers=1) as pool:
        first = pool.submit(store.register, workspace)
        try:
            assert at_publish.wait(timeout=5)
            assert not (directory / "settings.json").exists()
            registered_id, defaults = store.register(workspace)
            assert registered_id == workspace_id(workspace)
            assert defaults.tool_approval.mode == "always"
            edited = WorkspaceSettings(disabled_tools=["apply_patch"])
            store.save_by_id(registered_id, edited)
        finally:
            resume.set()
        assert first.result(timeout=5) == (registered_id, edited)
    assert store.load_by_id(registered_id) == edited
    assert {path.name for path in directory.iterdir()} == {"settings.json", "workspace.json"}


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


def _register(client, workspace):
    response = client.post("/workspaces", json={"path": str(workspace)})
    assert response.status_code == 200, response.text
    return response.json()


def test_settings_api_validation_and_persistence(tmp_path, sample_workspace):
    registration = {"path": str(sample_workspace)}
    alias = tmp_path / "alias"
    alias.symlink_to(sample_workspace, target_is_directory=True)
    defaults = WorkspaceSettings().model_dump()
    with _local_client() as client:
        assert client.post("/workspaces", json=registration, headers={"origin": "https://example.com"}).status_code == 403
        created = _register(client, alias)
        assert created == {
            "id": workspace_id(sample_workspace),
            "path": str(sample_workspace.resolve()),
            "git_available": True,
            "is_git_repo": False,
            "branch": None,
            "settings": {**defaults, "tool_approval": {"mode": "always", "tools": []}},
        }
        url = f"/workspaces/{created['id']}/settings"
        assert client.get(url).json() == created["settings"]
        for payload in (
            {"disabled_tools": ["unknown"]}, {"disabled_tools": "apply_patch"},
            {"tool_approval": {"mode": "selected", "tools": ["unknown"]}},
            {"tool_approval": {"mode": "never", "tools": ["apply_patch"]}},
            {"tool_approval": {"mode": "invalid", "tools": []}},
            {"agent": {"max_steps": 0}}, {"agent": {"max_run_seconds": "5"}},
            {"compaction_threshold_ratio": 0}, {"compaction_threshold_ratio": 1.1},
            {"compaction_threshold_ratio": True}, {"compaction_threshold_ratio": "0.8"},
            {"tail_preservation_ratio": -0.1}, {"tail_preservation_ratio": 1},
            {"tail_preservation_ratio": True}, {"tail_preservation_ratio": "0.2"},
            {"max_tool_output_chars": 255}, {"max_tool_output_chars": 0},
            {"max_tool_output_chars": -1}, {"max_tool_output_chars": True},
            {"max_tool_output_chars": 256.0}, {"max_tool_output_chars": "256"},
            {"max_tool_output_chars": None},
            {"hot_tail_messages": -1}, {"hot_tail_messages": True},
            {"hot_tail_messages": 2.0}, {"hot_tail_messages": "8"},
            {"hot_tail_messages": None},
        ):
            assert client.put(url, json=payload).status_code == 422
        policy = {"disabled_tools": ["git_log", "apply_patch", "git_log"],
                  "tool_approval": {"mode": "selected", "tools": ["git_diff", "git_diff"]},
                  "agent": {"max_steps": 17, "max_run_seconds": 45.5},
                  "compaction_threshold_ratio": 0.72,
                  "tail_preservation_ratio": 0.15,
                  "max_tool_output_chars": 4096,
                  "hot_tail_messages": 4}
        stored = {**policy, "disabled_tools": ["apply_patch", "git_log"],
                  "skill_sources": ["agents", "claude", "codex"],
                  "disabled_skills": [],
                  "tool_approval": {"mode": "selected", "tools": ["git_diff"]}}
        assert client.put(url, json=policy, headers={"origin": "https://example.com"}).status_code == 403
        assert client.put(url, json=policy).json() == stored
        assert _register(client, sample_workspace) == {**created, "settings": stored}
        chat = _create_chat(client, sample_workspace)
        assert client.delete(chat).status_code == 204
        assert client.get(url).json() == stored

    sample_workspace.rename(tmp_path / "moved")
    with _local_client() as client:
        assert client.get(url).json() == stored
        assert client.put(url, json={"disabled_tools": []}).json() == defaults
        deleted = client.delete(f"/workspaces/{created['id']}")
        assert deleted.json() == {"deleted_session_ids": []}
        assert client.get(url).status_code == 404


def test_settings_ids_require_settings_not_transcript_metadata(sample_workspace):
    with _local_client() as client:
        # A legacy transcript can exist without workspace registration/settings.
        client.app.state.sessions.create(workspace=str(sample_workspace))
        for invalid in (workspace_id(sample_workspace), "a" * 64, "a" * 63, "G" * 64, "A" * 64):
            url = f"/workspaces/{invalid}/settings"
            assert client.get(url).status_code == 404
            assert client.put(url, json={}).status_code == 404
        assert not list(client.app.state.transcripts.data_root.glob("workspaces/*/settings.json"))


def test_legacy_settings_are_known_without_metadata_and_registration_preserves_file(storage, monkeypatch):
    workspace, transcripts, directory = storage
    monkeypatch.setenv("HARNESS_DATA_DIR", str(transcripts.data_root))
    directory.mkdir(parents=True)
    settings_file = directory / "settings.json"
    legacy = b'{"disabled_tools":["retired-tool"],"tool_approval":{"mode":"selected","tools":["old-tool"]}}'
    settings_file.write_bytes(legacy)
    settings = WorkspaceSettings().model_dump() | json.loads(legacy)
    with _local_client() as client:
        url = f"/workspaces/{workspace_id(workspace)}/settings"
        assert client.get(url).json() == settings
        assert _register(client, workspace)["settings"] == settings
        assert settings_file.read_bytes() == legacy
        assert json.loads((directory / "workspace.json").read_text())["path"] == str(workspace.resolve())
        assert client.put(url, json=settings).json() == settings


def test_registration_and_id_settings_reject_incomplete_file(storage, monkeypatch):
    workspace, transcripts, directory = storage
    monkeypatch.setenv("HARNESS_DATA_DIR", str(transcripts.data_root))
    directory.mkdir(parents=True)
    settings_file = directory / "settings.json"
    settings_file.write_text("{}")
    with _local_client() as client:
        url = f"/workspaces/{workspace_id(workspace)}/settings"
        for response in (
            client.post("/workspaces", json={"path": str(workspace)}),
            client.get(url),
            client.put(url, json={"disabled_tools": []}),
        ):
            assert response.status_code == 500
            assert "Invalid workspace settings" in response.json()["detail"]
    assert settings_file.read_text() == "{}"


def test_registration_validates_path_and_permissions(tmp_path, monkeypatch):
    file = tmp_path / "file"
    file.touch()
    with _local_client() as client:
        for path in (file, tmp_path / "missing"):
            assert client.post("/workspaces", json={"path": str(path)}).status_code == 400

        def deny_access(path, mode):
            assert path == tmp_path.resolve()
            assert mode == workspace_settings.os.R_OK | workspace_settings.os.W_OK | workspace_settings.os.X_OK
            return False

        monkeypatch.setattr("harness.workspaces.inspection.os.access", deny_access)
        assert client.post("/workspaces", json={"path": str(tmp_path)}).status_code == 403
        assert not client.app.state.transcripts.data_root.exists()


def test_registration_reports_unavailable_git(sample_workspace, monkeypatch):
    monkeypatch.setattr("harness.workspaces.git.shutil.which", lambda _: None)
    with _local_client() as client:
        registered = _register(client, sample_workspace)
        assert not registered["git_available"]
        assert not registered["is_git_repo"]
        assert registered["branch"] is None


def test_registration_reports_unborn_and_detached_git_worktrees(sample_workspace):
    def git(*args):
        subprocess.run(["git", "-C", str(sample_workspace), *args], check=True, capture_output=True)

    git("init")
    git("symbolic-ref", "HEAD", "refs/heads/example")
    with _local_client() as client:
        unborn = _register(client, sample_workspace)
        assert unborn["git_available"] and unborn["is_git_repo"]
        assert unborn["branch"] == "example"
        git("-c", "user.name=Test", "-c", "user.email=test@example.com", "commit", "--allow-empty", "-m", "init")
        git("checkout", "--detach", "HEAD")
        assert _register(client, sample_workspace) == {**unborn, "branch": None}


def _create_chat(client, workspace):
    response = client.post("/sessions", json={
        "workspace_id": WorkspaceSettingsStore(client.app.state.sessions.data_root).register(workspace)[0],
    })
    assert response.status_code == 201
    url = f"/sessions/{response.json()['id']}"
    # Session creation no longer selects a provider; execution tests configure it.
    configured = client.put(f"{url}/settings", json={"provider": "deepseek", "model": DEFAULT_MODEL})
    assert configured.status_code == 200, configured.text
    return url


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
    with _local_client() as client, ThreadPoolExecutor(max_workers=1) as pool:
        registration = _register(client, sample_workspace)
        settings_url = f"/workspaces/{registration['id']}/settings"
        first = _create_chat(client, sample_workspace)
        second = _create_chat(client, sample_workspace)
        other = _create_chat(client, other_workspace)
        active = pool.submit(client.post, f"{first}/messages", json={"content": "active"})
        try:
            assert started.wait(timeout=5)
            assert client.put(settings_url, json={"disabled_tools": ["apply_patch"]}).status_code == 200
        finally:
            resume.set()
        assert "event: done" in active.result(timeout=5).text
        denied = client.post(f"{first}/messages", json={"content": "disabled"})
        assert denied.status_code == 200
        assert '"error_code": "unknown_tool"' in denied.text
        assert not (sample_workspace / "created.txt").exists()
        assert client.post(f"{second}/messages", json={"content": "second"}).status_code == 200
        assert client.post(f"{other}/messages", json={"content": "other"}).status_code == 200
        assert client.put(settings_url, json={"disabled_tools": []}).status_code == 200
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
    with TestClient(app, base_url="http://127.0.0.1", client=("127.0.0.1", 12345)) as client:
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
