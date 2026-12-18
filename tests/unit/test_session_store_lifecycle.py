"""Regression tests for direct-session persistence and run guards."""

import pytest

from harness.api.store import SessionInUseError, SessionStore
from harness.session_events.transcript import TranscriptStore


def test_direct_session_update_clear_and_reopen(tmp_path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    transcripts = TranscriptStore(tmp_path / "data")
    store = SessionStore(transcripts)
    session = store.create(workspace=str(workspace), model="deepseek-flash")

    updated = store.update_model(session.id, "deepseek-flash")
    assert updated is not None
    assert updated.workspace == str(workspace)
    cleared = store.clear_history(session.id)
    assert cleared is not None
    assert cleared.messages == []
    assert SessionStore(transcripts).get(session.id) == cleared


def test_missing_sessions_and_busy_session_guards(tmp_path):
    store = SessionStore(TranscriptStore(tmp_path / "data"))
    assert store.get("missing") is None
    assert store.clear_history("missing") is None
    assert store.update_model("missing", "deepseek-flash") is None
    session = store.create(model="deepseek-flash")
    assert store.begin_run(session.id)
    for operation in (
        lambda: store.clear_history(session.id),
        lambda: store.update_model(session.id, "deepseek-flash"),
        lambda: store.delete(session.id),
    ):
        with pytest.raises(SessionInUseError):
            operation()
    store.end_run(session.id)
    assert store.delete(session.id)
