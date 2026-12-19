"""Regression tests for direct-session persistence and run guards."""

import pytest

from harness.api.store import SessionInUseError, SessionRepository
from harness.session_events.transcript import TranscriptStore


def test_direct_session_update_clear_and_reopen(tmp_path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    transcripts = TranscriptStore(tmp_path / "data")
    store = SessionRepository(transcripts)
    session = store.create(workspace=str(workspace), model="deepseek-flash")

    updated = store.update_model(session.id, "deepseek-flash")
    assert updated is not None
    assert updated.workspace == str(workspace)
    cleared = store.clear_history(session.id)
    assert cleared is not None
    assert cleared.messages == []
    assert SessionRepository(transcripts).get(session.id) == cleared


def test_missing_sessions_and_busy_session_guards(tmp_path):
    store = SessionRepository(TranscriptStore(tmp_path / "data"))
    assert store.get("missing") is None
    assert store.clear_history("missing") is None
    assert store.update_model("missing", "deepseek-flash") is None
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    session = store.create(model="deepseek-flash", workspace=str(workspace))
    session_dir = store.open_transcript(session.id).path.parent
    blob = session_dir / "blobs" / "result.txt"
    blob.write_text("tool output")
    (session_dir / "blobs" / "workspace-link").symlink_to(workspace, target_is_directory=True)
    assert store.reserve_run(session.id)
    for operation in (
        lambda: store.clear_history(session.id),
        lambda: store.update_model(session.id, "deepseek-flash"),
        lambda: store.delete(session.id),
    ):
        with pytest.raises(SessionInUseError):
            operation()
    assert blob.read_text() == "tool output"
    store.release_run(session.id)
    assert store.delete(session.id)
    assert not session_dir.exists()
    assert workspace.is_dir()
    assert (session_dir.parents[1] / "workspace.json").is_file()
