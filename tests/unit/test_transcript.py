import pytest

from harness.session_events import TranscriptStore, workspace_id
from harness.session_events.transcript import TranscriptEvent


def test_workspace_identity_resolves_symlinks(tmp_path):
    workspace = tmp_path / "project"
    workspace.mkdir()
    alias = tmp_path / "alias"
    alias.symlink_to(workspace, target_is_directory=True)
    assert workspace_id(workspace) == workspace_id(alias)
    other = tmp_path / "other" / "project"
    other.mkdir(parents=True)
    assert workspace_id(workspace) != workspace_id(other)


def test_append_reopen_and_preserve_tool_relationship(tmp_path):
    workspace = tmp_path / "project"
    workspace.mkdir()
    store = TranscriptStore(tmp_path / "data")
    transcript = store.open_session(workspace_root=workspace, session_id="session-1")
    events = [
        TranscriptEvent(type="user_message", payload={"content": "hello\nworld"}),
        TranscriptEvent(type="tool_call", tool_call_id="call-1", payload={"name": "read_file"}),
        TranscriptEvent(type="tool_result", tool_call_id="call-1", payload={"content": "result"}),
    ]
    for event in events:
        transcript.append(event)
    original = transcript.path.read_bytes()
    reopened = store.open_session(workspace_root=workspace, session_id="session-1")
    assert reopened.path.read_bytes() == original
    assert reopened.read_events() == events
    assert len(original.splitlines()) == 3
    assert not transcript.path.is_relative_to(workspace)


def test_partial_tail_is_preserved_and_blocks_append(tmp_path):
    workspace = tmp_path / "project"
    workspace.mkdir()
    transcript = TranscriptStore(tmp_path / "data").open_session(workspace_root=workspace, session_id="s")
    transcript.path.write_bytes(b'{"partial":')
    with pytest.raises(ValueError, match="Incomplete"):
        transcript.append(TranscriptEvent(type="error"))
    assert transcript.path.read_bytes() == b'{"partial":'
    with pytest.raises(ValueError, match="Incomplete"):
        transcript.read_events()


def test_reject_workspace_storage_and_session_traversal(tmp_path):
    with pytest.raises(ValueError, match="outside"):
        TranscriptStore(tmp_path / "data").open_session(workspace_root=tmp_path, session_id="s")
    with pytest.raises(ValueError, match="safe identifier"):
        TranscriptStore(tmp_path).open_session(workspace_root=tmp_path, session_id="../escape")


def test_reset_replaces_history_and_leaves_no_temporary_file(tmp_path):
    store = TranscriptStore(tmp_path / "data")
    transcript = store.open_session(workspace_root=None, session_id="session-1")
    transcript.append(TranscriptEvent(type="user_message", payload={"content": "old"}))
    header = TranscriptEvent(type="session_started", payload={"session_id": "session-1"})

    transcript.reset(header)

    assert transcript.read_events() == [header]
    assert list(transcript.path.parent.glob(".transcript-*")) == []


def test_workspace_lookup_does_not_require_existing_directory(tmp_path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    store = TranscriptStore(tmp_path / "data")
    transcript = store.open_session(workspace_root=workspace, session_id="session-1")
    workspace.rmdir()

    found = store.workspace_transcripts(workspace)

    assert found["session-1"].path == transcript.path
