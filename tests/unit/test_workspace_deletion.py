import pytest
from fastapi.testclient import TestClient

from harness.api.app import create_app
from harness.api.store import SessionRepository
from harness.providers import DEFAULT_MODEL
from harness.session_events import TranscriptStore, workspace_id
from harness.session_events import transcript_store as transcript_storage
from harness.settings.workspace import WorkspaceSettings, WorkspaceSettingsStore


def session_payload(workspace, client):
    workspace_id, _ = WorkspaceSettingsStore(client.app.state.sessions.data_root).register(workspace)
    return {"workspace_id": workspace_id}


def local_client(app):
    return TestClient(app, base_url="http://127.0.0.1", client=("127.0.0.1", 1234))


def test_delete_workspace_preserves_files_and_other_chats(tmp_path):
    workspace = tmp_path / "project"
    workspace.mkdir()
    file = workspace / "code.py"
    file.write_text("keep me")
    other = tmp_path / "other"
    other.mkdir()
    app = create_app()
    with local_client(app) as client:
        first = client.post("/sessions", json=session_payload(workspace, client)).json()["id"]
        second = client.post("/sessions", json=session_payload(workspace, client)).json()["id"]
        unrelated = client.post("/sessions", json=session_payload(other, client)).json()["id"]
        unbound = app.state.sessions.create().id
        first_directory = app.state.sessions.open_transcript(first).path.parent
        second_directory = app.state.sessions.open_transcript(second).path.parent
        directory = first_directory.parents[1]
        (first_directory / "blobs" / "artifact").write_text("delete blob")
        (directory / "extra" / "nested").mkdir(parents=True)
        (directory / "extra" / "nested" / "data").write_text("delete extra data")
        # Never trust metadata to choose a deletion target.
        (directory / "workspace.json").write_text('{"path": "/"}')
        response = client.delete(f"/workspaces/{workspace_id(workspace)}")
        assert response.status_code == 200
        assert set(response.json()["deleted_session_ids"]) == {first, second}
        assert client.get(f"/sessions/{first}").status_code == 404
        assert client.get(f"/sessions/{unrelated}").status_code == 200
        assert client.get(f"/sessions/{unbound}").status_code == 200
        assert not first_directory.exists()
        assert not second_directory.exists()
        assert not directory.exists()
        assert file.read_text() == "keep me"
        assert client.delete(f"/workspaces/{workspace_id(workspace)}").status_code == 404


def test_individual_chat_delete_preserves_settings_but_workspace_delete_removes_them(tmp_path):
    workspace = tmp_path / "project"
    workspace.mkdir()
    app = create_app()
    settings = WorkspaceSettings(disabled_tools=["apply_patch"])
    with local_client(app) as client:
        first = client.post("/sessions", json=session_payload(workspace, client)).json()["id"]
        second = client.post("/sessions", json=session_payload(workspace, client)).json()["id"]
        directory = app.state.sessions.open_transcript(first).path.parents[2]
        settings_store = WorkspaceSettingsStore(app.state.sessions.data_root)
        settings_store.save(workspace, settings)
        (directory / "unrelated.json").write_text("delete shared data")

        assert client.delete(f"/sessions/{first}").status_code == 204
        assert settings_store.load_by_id(directory.name) == settings
        response = client.delete(f"/workspaces/{directory.name}")
        assert response.status_code == 200
        assert response.json()["deleted_session_ids"] == [second]
        assert not directory.exists()
        assert client.get(f"/workspaces/{directory.name}/settings").status_code == 404
        assert client.post("/sessions", json=session_payload(workspace, client)).is_success
        assert settings_store.load(workspace).tool_approval.mode == "always"
        assert (directory / "settings.json").exists()


@pytest.mark.parametrize("project_state", ["present", "moved", "missing"])
def test_delete_settings_only_workspace_without_sessions(tmp_path, project_state):
    workspace = tmp_path / "project"
    workspace.mkdir()
    app = create_app()
    with local_client(app) as client:
        registration = client.post("/workspaces", json={"path": str(workspace)})
        assert registration.status_code == 200
        identifier = registration.json()["id"]
        directory = app.state.sessions.data_root / "workspaces" / identifier
        assert sorted(path.name for path in directory.iterdir()) == ["settings.json", "workspace.json"]
        if project_state == "moved":
            workspace.rename(tmp_path / "moved")
        elif project_state == "missing":
            workspace.rmdir()
        response = client.delete(f"/workspaces/{identifier}")
        assert response.status_code == 200
        assert response.json() == {"deleted_session_ids": []}
        assert not directory.exists()
        assert client.get(f"/workspaces/{identifier}/settings").status_code == 404
        if project_state == "present":
            assert workspace.is_dir()
        elif project_state == "moved":
            assert (tmp_path / "moved").is_dir()


def test_delete_by_id_after_project_path_is_replaced_by_symlink(tmp_path):
    workspace = tmp_path / "project"
    workspace.mkdir()
    app = create_app()
    with local_client(app) as client:
        sid = client.post("/sessions", json=session_payload(workspace, client)).json()["id"]
        directory = app.state.sessions.open_transcript(sid).path.parents[2]
        workspace.rename(tmp_path / "moved")
        other = tmp_path / "other"
        other.mkdir()
        sentinel = other / "code.py"
        sentinel.write_text("keep")
        workspace.symlink_to(other, target_is_directory=True)
        response = client.delete(f"/workspaces/{directory.name}")
        assert response.status_code == 200
        assert response.json() == {"deleted_session_ids": [sid]}
        assert not directory.exists()
        assert workspace.is_symlink()
        assert sentinel.read_text() == "keep"
        assert (tmp_path / "moved").is_dir()


@pytest.mark.parametrize("depth", [0, 1, 2, 3])
@pytest.mark.parametrize("dangling", [False, True])
def test_delete_workspace_refuses_linked_app_data_directories(tmp_path, depth, dangling):
    workspace = tmp_path / "project"
    workspace.mkdir()
    transcripts = TranscriptStore(tmp_path / "data")
    sessions = transcripts.session_path(workspace_root=workspace, session_id="s").parents[1]
    path = (transcripts.data_root, sessions.parents[1], sessions.parent, sessions)[depth]
    path.parent.mkdir(parents=True, exist_ok=True)
    external = tmp_path / "outside"
    sentinel = external / sessions.relative_to(path) / "s" / "events.jsonl"
    if not dangling:
        sentinel.parent.mkdir(parents=True)
        sentinel.write_text("keep outside storage")
    path.symlink_to(external, target_is_directory=True)

    repository = SessionRepository(transcripts)
    with pytest.raises(ValueError, match="Unsafe app-data directory"):
        repository.delete_workspace(workspace_id(workspace))
    assert path.is_symlink()
    if dangling:
        assert not external.exists()
    else:
        assert sentinel.read_text() == "keep outside storage"


@pytest.mark.parametrize("depth", [0, 1, 2, 3])
def test_delete_rejects_symlink_substitution_after_validation(tmp_path, monkeypatch, depth):
    workspace = tmp_path / "project"
    workspace.mkdir()
    transcripts = TranscriptStore(tmp_path / "data")
    transcript = transcripts.open_session(workspace_root=workspace, session_id="s")
    directory = transcript.path.parents[2]
    paths = (transcripts.data_root, directory.parent, directory, directory / "sessions")
    target = paths[depth]
    external = tmp_path / "outside"
    sentinel = external / transcript.path.relative_to(target)
    sentinel.parent.mkdir(parents=True)
    sentinel.write_text("keep outside storage")
    watched = (transcripts.data_root, "workspaces", directory.name, "sessions")[depth]
    open_directory = transcript_storage.os.open
    substituted = False

    def substitute(path, flags, mode=0o777, *, dir_fd=None):
        nonlocal substituted
        if path == watched and not substituted:
            substituted = True
            target.rename(tmp_path / "saved")
            target.symlink_to(external, target_is_directory=True)
        return open_directory(path, flags, mode, dir_fd=dir_fd)

    monkeypatch.setattr(transcript_storage.os, "open", substitute)
    with pytest.raises(ValueError, match="Unsafe app-data directory"):
        SessionRepository(transcripts).delete_workspace(directory.name)
    assert substituted
    assert target.is_symlink()
    assert sentinel.read_text() == "keep outside storage"


@pytest.mark.parametrize("depth", [0, 1, 2])
def test_rmtree_is_anchored_to_validated_ancestors(tmp_path, monkeypatch, depth):
    workspace = tmp_path / "project"
    workspace.mkdir()
    transcripts = TranscriptStore(tmp_path / "data")
    transcript = transcripts.open_session(workspace_root=workspace, session_id="s")
    directory = transcript.path.parents[2]
    target = (transcripts.data_root, directory.parent, directory)[depth]
    external = tmp_path / "outside"
    sentinel = external / transcript.path.relative_to(target)
    sentinel.parent.mkdir(parents=True)
    sentinel.write_text("keep outside storage")
    remove_tree = transcript_storage.rmtree

    def substitute_before_removal(path, *, dir_fd):
        target.rename(tmp_path / "saved")
        target.symlink_to(external, target_is_directory=True)
        remove_tree(path, dir_fd=dir_fd)

    substitute_before_removal.avoids_symlink_attacks = remove_tree.avoids_symlink_attacks
    monkeypatch.setattr(transcript_storage, "rmtree", substitute_before_removal)
    if depth == 2:
        with pytest.raises(OSError):
            SessionRepository(transcripts).delete_workspace(directory.name)
    else:
        assert SessionRepository(transcripts).delete_workspace(directory.name) == ["s"]
    assert target.is_symlink()
    assert sentinel.read_text() == "keep outside storage"
    assert workspace.is_dir()


def test_delete_workspace_unlinks_nested_symlinks_without_following_them(tmp_path):
    workspace = tmp_path / "project"
    workspace.mkdir()
    sentinel = workspace / "code.py"
    sentinel.write_text("keep project files")
    transcripts = TranscriptStore(tmp_path / "data")
    transcript = transcripts.open_session(workspace_root=workspace, session_id="s")
    directory = transcript.path.parents[2]
    for name in ("settings.json", "workspace.json", "extra"):
        (directory / name).unlink(missing_ok=True)
        (directory / name).symlink_to(workspace, target_is_directory=True)
    (directory / "sessions" / "linked-session").symlink_to(workspace, target_is_directory=True)
    (transcript.path.parent / "blobs").symlink_to(workspace, target_is_directory=True)
    SessionRepository(transcripts).delete_workspace(directory.name)
    assert not directory.exists()
    assert sentinel.read_text() == "keep project files"


@pytest.mark.parametrize("missing_log", [False, True])
def test_delete_workspace_rejects_active_runs_before_any_deletion(tmp_path, missing_log):
    workspace = tmp_path / "project"
    workspace.mkdir()
    app = create_app()
    with local_client(app) as client:
        first = client.post("/sessions", json=session_payload(workspace, client)).json()["id"]
        second = client.post("/sessions", json=session_payload(workspace, client)).json()["id"]
        assert app.state.sessions.reserve_run(second)
        transcript = app.state.sessions.open_transcript(second)
        storage_directory = transcript.path.parents[2]
        WorkspaceSettingsStore(app.state.sessions.data_root).register(workspace)
        (storage_directory / "extra.json").write_text("keep")
        if missing_log:
            transcript.path.unlink()
        before = {p.relative_to(storage_directory): p.read_bytes() for p in storage_directory.rglob("*") if p.is_file()}
        try:
            response = client.delete(f"/workspaces/{storage_directory.name}")
            assert response.status_code == 409
            assert response.json() == {"detail": {"error": "run_in_progress"}}
            after = {p.relative_to(storage_directory): p.read_bytes() for p in storage_directory.rglob("*") if p.is_file()}
            assert after == before
            assert client.get(f"/sessions/{first}").status_code == 200
        finally:
            app.state.sessions.release_run(second)
        assert client.delete(f"/workspaces/{storage_directory.name}").status_code == 200


@pytest.mark.parametrize("identifier", ["a" * 64, "a" * 63, "G" * 64, "A" * 64, "invalid", "%2E%2E", "%2E%2E%2Foutside", "%2Ftmp", "a%00b"])
def test_delete_unknown_or_invalid_id_is_safe_404(tmp_path, identifier):
    workspace = tmp_path / "project"
    workspace.mkdir()
    app = create_app()
    with local_client(app) as client:
        registered = client.post("/workspaces", json={"path": str(workspace)}).json()["id"]
        directory = app.state.sessions.data_root / "workspaces" / registered
        before = (directory / "settings.json").read_bytes()
        assert client.delete(f"/workspaces/{identifier}").status_code == 404
        assert (directory / "settings.json").read_bytes() == before
        assert workspace.is_dir()


def test_delete_unknown_id_does_not_create_app_data():
    app = create_app()
    with local_client(app) as client:
        assert client.delete(f"/workspaces/{'a' * 64}").status_code == 404
        assert not app.state.sessions.data_root.exists()


def test_old_path_query_delete_contract_is_removed(tmp_path):
    workspace = tmp_path / "project"
    workspace.mkdir()
    app = create_app()
    with local_client(app) as client:
        identifier = client.post("/workspaces", json={"path": str(workspace)}).json()["id"]
        response = client.delete("/workspaces", params={"path": str(workspace)})
        assert response.status_code == 405
        assert client.get(f"/workspaces/{identifier}/settings").status_code == 200


@pytest.mark.parametrize("base_url,peer,origin", [
    ("http://127.0.0.1", "127.0.0.1", "https://example.com"),
    ("http://example.com", "127.0.0.1", None),
    ("http://127.0.0.1", "192.0.2.1", None),
])
def test_workspace_delete_requires_local_access(tmp_path, base_url, peer, origin):
    workspace = tmp_path / "project"
    workspace.mkdir()
    app = create_app()
    with local_client(app) as client:
        identifier = client.post("/workspaces", json={"path": str(workspace)}).json()["id"]
        directory = app.state.sessions.data_root / "workspaces" / identifier
        before = (directory / "settings.json").read_bytes()
    with TestClient(app, base_url=base_url, client=(peer, 1234)) as client:
        response = client.delete(f"/workspaces/{identifier}", headers={"origin": origin} if origin else {})
        assert response.status_code == 403
    assert (directory / "settings.json").read_bytes() == before
