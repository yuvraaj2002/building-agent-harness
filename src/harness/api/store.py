from __future__ import annotations

import json
import sqlite3
import threading
from collections.abc import Callable
from pathlib import Path
from uuid import uuid4

from harness.providers import DEFAULT_MODEL
from harness.types import Session

_SCHEMA = """
CREATE TABLE IF NOT EXISTS sessions (
    id TEXT PRIMARY KEY,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    model TEXT,
    workspace TEXT,
    source_repo TEXT,
    baseline_sha TEXT,
    input_tokens INTEGER NOT NULL DEFAULT 0,
    output_tokens INTEGER NOT NULL DEFAULT 0,
    messages_json TEXT NOT NULL DEFAULT '[]'
);
"""


class SessionInUseError(RuntimeError):
    """A session with in-flight work cannot be deleted."""


class SessionStore:
    """SQLite-backed session persistence for the local API bridge."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self._lock = threading.Lock()
        self._busy: set[str] = set()
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(self.db_path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        with self._lock:
            self._conn.execute(_SCHEMA)
            columns = {row[1] for row in self._conn.execute("PRAGMA table_info(sessions)")}
            for column in ("source_repo", "baseline_sha"):
                if column not in columns:
                    self._conn.execute(f"ALTER TABLE sessions ADD COLUMN {column} TEXT")
            if "context_json" not in columns:
                self._conn.execute("ALTER TABLE sessions ADD COLUMN context_json TEXT")
            rows = self._conn.execute("SELECT id, model FROM sessions WHERE model IS NOT NULL").fetchall()
            for row in rows:
                model = row["model"]
                if model.strip().removesuffix(":latest").casefold() != DEFAULT_MODEL.removesuffix(":latest").casefold():
                    self._conn.execute(
                        "UPDATE sessions SET model = ?, context_json = NULL WHERE id = ?",
                        (DEFAULT_MODEL, row["id"]),
                    )
            self._conn.commit()

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    def begin_run(self, session_id: str) -> bool:
        """Mark session busy. Returns False if a run is already active."""
        with self._lock:
            if self._conn.execute("SELECT 1 FROM sessions WHERE id = ?", (session_id,)).fetchone() is None:
                raise LookupError(session_id)
            if session_id in self._busy:
                return False
            self._busy.add(session_id)
            return True

    def end_run(self, session_id: str) -> None:
        with self._lock:
            self._busy.discard(session_id)


    def create(
        self,
        *,
        model: str | None = None,
        workspace: str | None = None,
        source_repo: str | None = None,
        baseline_sha: str | None = None,
        session_id: str | None = None,
    ) -> Session:
        session = Session(
            id=session_id or str(uuid4()),
            messages=[],
            model=model,
            workspace=workspace,
            source_repo=source_repo,
            baseline_sha=baseline_sha,
        )
        self.save(session)
        return session

    def get(self, session_id: str) -> Session | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM sessions WHERE id = ?",
                (session_id,),
            ).fetchone()
        if row is None:
            return None
        return self._row_to_session(row)

    def delete(self, session_id: str) -> bool:
        """Delete atomically with the run guard; never delete in-flight work."""
        with self._lock:
            if session_id in self._busy:
                raise SessionInUseError(session_id)
            cursor = self._conn.execute("DELETE FROM sessions WHERE id = ?", (session_id,))
            self._conn.commit()
            return cursor.rowcount > 0

    def clear_history(self, session_id: str, *, before_commit: Callable[[Session], None]) -> Session | None:
        """Clear message/context state while preventing a concurrent run claim."""
        with self._lock:
            if session_id in self._busy:
                raise SessionInUseError(session_id)
            row = self._conn.execute(
                "SELECT * FROM sessions WHERE id = ?", (session_id,),
            ).fetchone()
            if row is None:
                return None
            session = self._row_to_session(row)
            session.messages = []
            session.context = None
            session.input_tokens = 0
            session.output_tokens = 0
            session.touch()
            # SQLite and the JSONL file cannot share one transaction. Clear the
            # transcript while holding the run guard, then persist empty history.
            before_commit(session)
            self._conn.execute(
                "UPDATE sessions SET messages_json = '[]', context_json = NULL, input_tokens = 0, output_tokens = 0, updated_at = ? WHERE id = ?",
                (session.updated_at.isoformat(), session_id),
            )
            self._conn.commit()
            return session

    def update_model(self, session_id: str, model: str) -> Session | None:
        """Persist a session's model when it has no active run."""
        with self._lock, self._conn:
            if session_id in self._busy:
                raise SessionInUseError(session_id)
            row = self._conn.execute(
                "SELECT * FROM sessions WHERE id = ?", (session_id,),
            ).fetchone()
            if row is None:
                return None
            session = self._row_to_session(row)
            session.model = model
            session.context = None
            session.touch()
            payload = session.model_dump(mode="json")
            self._conn.execute(
                "UPDATE sessions SET model = ?, updated_at = ?, context_json = NULL WHERE id = ?",
                (model, payload["updated_at"], session_id),
            )
            return session

    def save(self, session: Session) -> None:
        payload = session.model_dump(mode="json")
        messages_json = json.dumps(payload["messages"])
        with self._lock, self._conn:
            self._conn.execute(
                """
                INSERT INTO sessions (
                    id, created_at, updated_at, model, workspace, source_repo, baseline_sha,
                    input_tokens, output_tokens, messages_json, context_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    updated_at = excluded.updated_at,
                    model = excluded.model,
                    workspace = excluded.workspace,
                    source_repo = excluded.source_repo,
                    baseline_sha = excluded.baseline_sha,
                    input_tokens = excluded.input_tokens,
                    output_tokens = excluded.output_tokens,
                    messages_json = excluded.messages_json,
                    context_json = excluded.context_json
                """,
                (
                    session.id,
                    payload["created_at"],
                    payload["updated_at"],
                    session.model,
                    session.workspace,
                    session.source_repo,
                    session.baseline_sha,
                    session.input_tokens,
                    session.output_tokens,
                    messages_json,
                    session.context.model_dump_json() if session.context else None,
                ),
            )

    @staticmethod
    def _row_to_session(row: sqlite3.Row) -> Session:
        return Session.model_validate(
            {
                "id": row["id"],
                "created_at": row["created_at"],
                "updated_at": row["updated_at"],
                "model": row["model"],
                "workspace": row["workspace"],
                "source_repo": row["source_repo"],
                "baseline_sha": row["baseline_sha"],
                "input_tokens": row["input_tokens"],
                "output_tokens": row["output_tokens"],
                "messages": json.loads(row["messages_json"]),
                "context": json.loads(row["context_json"]) if row["context_json"] else None,
            }
        )
