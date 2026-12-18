"""Copy legacy SQLite sessions into their JSONL transcripts while the app is stopped."""

from __future__ import annotations

import argparse
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
from shutil import copyfileobj
import sqlite3
from tempfile import NamedTemporaryFile

from harness.session_events import TranscriptStore, application_data_dir
from harness.session_events.events import SessionEvent, SessionEventType
from harness.session_events.transcript import Transcript
from harness.types import Message, Session
from harness.types.context import ContextSnapshot


_MESSAGE_EVENTS = {
    SessionEventType.USER_MESSAGE,
    SessionEventType.ASSISTANT_MESSAGE,
    SessionEventType.TOOL_RESULT,
    SessionEventType.MESSAGE_UPDATED,
}


def read_legacy_sessions(path: Path) -> list[Session]:
    uri = path.expanduser().resolve(strict=True).as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as connection:
        connection.row_factory = sqlite3.Row
        sessions = []
        for row in connection.execute("SELECT * FROM sessions ORDER BY id"):
            payload = dict(row)
            payload["messages"] = json.loads(payload.pop("messages_json"))
            context = payload.pop("context_json", None)
            payload["context"] = json.loads(context) if context else None
            sessions.append(Session.model_validate(payload))
        return sessions


def recover_recorded_suffix(session: Session, events: list[SessionEvent]) -> None:
    """Keep complete message records from a run that outlived the SQLite snapshot."""
    snapshot_time = session.updated_at
    for event in events:
        if event.session_id not in (None, session.id):
            raise ValueError(f"Transcript contains an event for a different session: {session.id}")
        if event.timestamp <= snapshot_time:
            continue
        if event.type == SessionEventType.CONTEXT_UPDATED:
            session.context = ContextSnapshot.model_validate(event.payload)
            session.updated_at = event.timestamp
            continue
        if event.type not in _MESSAGE_EVENTS:
            continue
        index = event.payload.get("message_index")
        if not isinstance(index, int) or isinstance(index, bool) or not 0 <= index <= len(session.messages):
            raise ValueError(f"Cannot reconcile message position for session {session.id}")
        message = Message.model_validate(event.payload["message"])
        if index < len(session.messages):
            prior = session.messages[index]
            if prior.created_at != message.created_at or prior.role != message.role:
                raise ValueError(f"Conflicting recorded message {index} for session {session.id}")
            session.messages[index] = message
        elif event.type == SessionEventType.MESSAGE_UPDATED:
            raise ValueError(f"Missing original message {index} for session {session.id}")
        else:
            session.messages.append(message)
            if message.usage is not None:
                session.input_tokens += message.usage.input_tokens or 0
                session.output_tokens += message.usage.output_tokens or 0
        session.updated_at = event.timestamp


def session_imports(database: Path, transcripts: TranscriptStore) -> list[tuple[Path, Session]]:
    existing = {}
    for namespace in ("unbound", "workspaces/*"):
        for name in ("events.jsonl", "transcript.jsonl"):
            for path in transcripts.data_root.glob(f"{namespace}/sessions/*/{name}"):
                existing.setdefault(path.parent.name, set()).add(path)
    imports = []
    for session in read_legacy_sessions(database):
        path = transcripts.session_path(
            workspace_root=session.workspace,
            session_id=session.id,
        )
        if existing.get(session.id, set()) - {path}:
            raise ValueError(f"Unexpected transcript location for session {session.id}")
        if path.is_file():
            events = Transcript(path).read_events()
            if any(event.type == SessionEventType.SESSION_IMPORTED for event in events):
                continue
            recover_recorded_suffix(session, events)
        imports.append((path, session))
    return imports


def write_atomically(path: Path, content: bytes, *, preserve_existing: bool = False) -> None:
    with NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        temporary = Path(stream.name)
        try:
            if preserve_existing and path.is_file():
                with path.open("rb") as existing:
                    copyfileobj(existing, stream)
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
            temporary.replace(path)
            descriptor = os.open(path.parent, os.O_RDONLY)
            try:
                os.fsync(descriptor)
            finally:
                os.close(descriptor)
        finally:
            temporary.unlink(missing_ok=True)


def migrate(database: Path, transcripts: TranscriptStore, *, apply: bool = False) -> int:
    database = database.expanduser().resolve(strict=True)
    source = hashlib.sha256(os.fsencode(database)).hexdigest()[:16]
    receipt = transcripts.data_root / f".legacy-session-import-{source}.jsonl"
    if receipt.is_file():
        return 0
    imports = session_imports(database, transcripts)
    if apply:
        transcripts.data_root.mkdir(parents=True, exist_ok=True, mode=0o700)
        for path, session in imports:
            path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            event = SessionEvent(
                type=SessionEventType.SESSION_IMPORTED,
                session_id=session.id,
                payload={"session": session.model_dump(mode="json")},
            )
            write_atomically(path, (event.model_dump_json() + "\n").encode(), preserve_existing=True)
        # A completed receipt prevents a later run from resurrecting deleted sessions.
        write_atomically(receipt, (json.dumps({"sessions_imported": len(imports)}) + "\n").encode())
    return len(imports)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("database", type=Path, help="Path to the legacy session database.")
    parser.add_argument("--data-dir", type=Path, default=application_data_dir(),
                        help="Transcript directory used by the harness.")
    parser.add_argument("--apply", action="store_true",
                        help="Write the import after stopping the harness. Defaults to a dry run.")
    args = parser.parse_args()
    try:
        count = migrate(args.database, TranscriptStore(args.data_dir), apply=args.apply)
    except (OSError, ValueError, KeyError, sqlite3.Error) as error:
        parser.exit(1, f"Session import failed: {error}\n")
    action = "Imported" if args.apply else "Would import"
    print(f"{action} {count} legacy sessions. The SQLite database was opened read-only.")


if __name__ == "__main__":
    main()
