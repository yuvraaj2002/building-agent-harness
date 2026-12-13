import json
import sqlite3
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

from harness.enums import RoleEnum
from harness.session_events import TranscriptStore
from harness.session_events.events import SessionEvent, SessionEventType
from harness.session_events.replay import replay_session
from harness.types import Message, Session, TokenUsage


SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "migrate_sessions_to_jsonl.py"


def legacy_database(path: Path, *sessions: Session) -> None:
    """Simulate the legacy table before optional provenance and context columns."""
    with sqlite3.connect(path) as connection:
        connection.execute(
            """
            CREATE TABLE sessions (
                id TEXT PRIMARY KEY, created_at TEXT, updated_at TEXT,
                model TEXT, workspace TEXT, input_tokens INTEGER,
                output_tokens INTEGER, messages_json TEXT
            )
            """
        )
        connection.executemany(
            "INSERT INTO sessions VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            [
                (
                    session.id, session.created_at.isoformat(), session.updated_at.isoformat(),
                    session.model, session.workspace, session.input_tokens, session.output_tokens,
                    json.dumps([message.model_dump(mode="json") for message in session.messages]),
                )
                for session in sessions
            ],
        )


def run_migration(path: Path, data_dir: Path, *, apply: bool = False):
    command = [sys.executable, str(SCRIPT), str(path), "--data-dir", str(data_dir)]
    if apply:
        command.append("--apply")
    return subprocess.run(command, capture_output=True, text=True)


def test_import_missing_and_empty_transcripts_without_changing_database(tmp_path):
    path = tmp_path / "sessions.db"
    data_dir = tmp_path / "data"
    empty = Session(id="empty")
    saved = Session(id="saved", messages=[Message(role=RoleEnum.USER, content="Persist me")])
    legacy_database(path, empty, saved)
    original_database = path.read_bytes()
    transcripts = TranscriptStore(data_dir)
    empty_transcript = transcripts.open_session(workspace_root=None, session_id=empty.id)
    saved_path = transcripts.session_path(workspace_root=None, session_id=saved.id)

    dry_run = run_migration(path, data_dir)
    assert dry_run.returncode == 0, dry_run.stderr
    assert "Would import 2" in dry_run.stdout
    assert not saved_path.exists()
    assert empty_transcript.path.read_bytes() == b""

    applied = run_migration(path, data_dir, apply=True)
    assert applied.returncode == 0, applied.stderr
    assert "Imported 2" in applied.stdout
    assert path.read_bytes() == original_database
    for session in (empty, saved):
        transcript = transcripts.open_session(workspace_root=None, session_id=session.id)
        imported, = transcript.read_events()
        assert imported.type == SessionEventType.SESSION_IMPORTED
        assert Session.model_validate(imported.payload["session"]) == session
        assert replay_session(transcript, session.id) == session

    saved_path.unlink()
    repeated = run_migration(path, data_dir, apply=True)
    assert repeated.returncode == 0, repeated.stderr
    assert "Imported 0" in repeated.stdout
    assert not saved_path.exists()


def test_import_preserves_raw_events_and_recovers_newer_messages(tmp_path):
    path = tmp_path / "sessions.db"
    data_dir = tmp_path / "data"
    now = datetime.now(timezone.utc)
    user = Message(role=RoleEnum.USER, content="Question", created_at=now)
    assistant = Message(
        role=RoleEnum.ASSISTANT, content="Answer", created_at=now + timedelta(seconds=1),
        usage=TokenUsage(input_tokens=3, output_tokens=2),
    )
    session = Session(id="session", messages=[user], updated_at=now, input_tokens=8)
    legacy_database(path, session)
    transcript = TranscriptStore(data_dir).open_session(workspace_root=None, session_id=session.id)
    transcript.append(SessionEvent(
        type=SessionEventType.ASSISTANT_MESSAGE,
        session_id=session.id,
        timestamp=assistant.created_at,
        payload={"message_index": 1, "message": assistant.model_dump(mode="json")},
    ))
    original_transcript = transcript.path.read_bytes()

    result = run_migration(path, data_dir, apply=True)
    assert result.returncode == 0, result.stderr
    assert transcript.path.read_bytes().startswith(original_transcript)
    snapshot = replay_session(transcript, session.id)
    assert snapshot is not None
    assert snapshot.messages == [user, assistant]
    assert snapshot.input_tokens == 11
    assert snapshot.output_tokens == 2


def test_import_conflict_fails_before_writing_any_session(tmp_path):
    path = tmp_path / "sessions.db"
    data_dir = tmp_path / "data"
    session = Session(id="z-conflict")
    legacy_database(path, Session(id="a-unwritten"), session)
    transcripts = TranscriptStore(data_dir)
    transcript = transcripts.open_session(workspace_root=None, session_id=session.id)
    transcript.append(SessionEvent(
        type=SessionEventType.USER_MESSAGE,
        session_id=session.id,
        timestamp=session.updated_at + timedelta(seconds=1),
        payload={"message_index": 2},
    ))
    original_transcript = transcript.path.read_bytes()

    result = run_migration(path, data_dir, apply=True)
    assert result.returncode != 0
    assert "Cannot reconcile message position" in result.stderr
    assert transcript.path.read_bytes() == original_transcript
    assert not transcripts.session_path(workspace_root=None, session_id="a-unwritten").exists()
