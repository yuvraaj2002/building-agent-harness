from __future__ import annotations

import json
import os
import stat
from contextlib import contextmanager
import threading
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Literal
from uuid import uuid4, uuid7

from harness.tools.approvals import ApprovalBroker
from harness.providers.registry import DEFAULT_PROVIDER, provider_registry
from harness.session_events.events import RuntimeEvent, SessionEvent, SessionEventHandler, SessionEventType
from harness.session_events.replay import replay_session
from harness.session_events.transcript import Transcript, TranscriptStore
from harness.session_events.transcript_store import check_storage_directory
from harness.types import Session
from harness.types.steer import PendingSteer


class SessionInUseError(RuntimeError):
    """The session has a run in progress."""


@dataclass
class _ActiveRun:
    run_id: str
    pending_steer: PendingSteer | None = None


class SessionRepository:
    """Load and save session state using its JSONL transcript."""

    def __init__(self, transcripts: TranscriptStore) -> None:
        self.transcripts = transcripts
        self.data_root = transcripts.data_root
        self.approvals = ApprovalBroker()
        self._lock = threading.RLock()
        self._busy: dict[str, _ActiveRun | None] = {}

    def close(self) -> None:
        """The file store holds no open handles between operations."""

    def reserve_run_if_free(self, session_id: str) -> bool:
        """Mark a session busy. Return False if it already has an active run."""
        with self._lock:
            if session_id in self._busy:
                return False
            transcript = self.transcripts.find_session(session_id)
            if transcript is None or transcript.path.stat().st_size == 0:
                raise LookupError(session_id)
            self._busy[session_id] = None
            return True

    def start_steering(self, session_id: str, run_id: str) -> None:
        with self._lock:
            self._busy[session_id] = _ActiveRun(run_id)

    def queue_steer(
        self, session_id: str, run_id: str, content: str,
    ) -> PendingSteer | Literal["run_not_active", "steer_already_pending"]:
        with self._lock:
            run = self._busy.get(session_id)
            if run is None or run.run_id != run_id:
                return "run_not_active"
            if run.pending_steer is not None:
                return "steer_already_pending"
            steer = PendingSteer(steer_id=str(uuid4()), content=content)
            run.pending_steer = steer
            return steer

    def update_pending_steer(
        self, session_id: str, run_id: str, steer_id: str, content: str,
    ) -> Literal["run_not_active", "steer_not_pending"] | None:
        with self._lock:
            run = self._busy.get(session_id)
            if run is None or run.run_id != run_id:
                return "run_not_active"
            if run.pending_steer is None or run.pending_steer.steer_id != steer_id:
                return "steer_not_pending"
            run.pending_steer = PendingSteer(steer_id=steer_id, content=content)
            return None

    def take_pending_steer(self, session_id: str, run_id: str) -> PendingSteer | None:
        with self._lock:
            run = self._busy.get(session_id)
            if run is None or run.run_id != run_id:
                return None
            steer = run.pending_steer
            run.pending_steer = None
            return steer

    def stop_steering(self, session_id: str) -> PendingSteer | None:
        with self._lock:
            # Cleanup can still be waiting for a timed-out worker.
            run = self._busy[session_id]
            self._busy[session_id] = None
            return run.pending_steer if run is not None else None

    def delete_pending_steer(
        self, session_id: str, run_id: str, steer_id: str,
    ) -> Literal["run_not_active", "steer_not_pending"] | None:
        with self._lock:
            run = self._busy.get(session_id)
            if run is None or run.run_id != run_id:
                return "run_not_active"
            steer = run.pending_steer
            if steer is None or steer.steer_id != steer_id:
                return "steer_not_pending"
            run.pending_steer = None
            return None

    def release_run(self, session_id: str) -> None:
        with self._lock:
            self._busy.pop(session_id, None)

    def create(
        self,
        *,
        model: str | None = None,
        provider: str | None = DEFAULT_PROVIDER,
        workspace: str | None = None,
        session_id: str | None = None,
    ) -> Session:
        session = Session(
            id=session_id or str(uuid7()),
            model=model,
            provider=provider,
            workspace=workspace,
        )
        with self._lock:
            if self.transcripts.find_session(session.id) is not None:
                raise FileExistsError(f"Session already exists: {session.id}")
            transcript = self.transcripts.open_session(
                workspace_root=workspace, session_id=session.id,
            )
            handler = SessionEventHandler(transcript, session_id=session.id)
            try:
                handler.emit(RuntimeEvent(
                    type=SessionEventType.SESSION_STARTED, data=self._header(session),
                ))
                (transcript.path.parent / "blobs").mkdir(mode=0o700, exist_ok=True)
                (transcript.path.parent / "settings.json").write_text("{}\n", encoding="utf-8")
                metadata = json.dumps(self._header(session), indent=2) + "\n"
                (transcript.path.parent / "meta.json").write_text(metadata, encoding="utf-8")
            except Exception:
                transcript.delete()
                raise
        return session

    def get(self, session_id: str) -> Session | None:
        with self._lock:
            transcript = self.transcripts.find_session(session_id)
            return self._replay(transcript, session_id)

    @staticmethod
    def _replay(transcript: Transcript | None, session_id: str) -> Session | None:
        """Treat a missing transcript as a missing session."""
        if transcript is None:
            return None
        return replay_session(transcript, session_id)

    def open_transcript(self, session_id: str) -> Transcript:
        """Access the existing event file even when its workspace was moved."""
        with self._lock:
            transcript = self.transcripts.find_session(session_id)
            if transcript is None:
                raise LookupError(session_id)
            return transcript

    def workspace_session_metadata(self, workspace_id: str) -> list[dict]:
        """Return lightweight summaries from valid session metadata files."""
        result = []
        for session_id in self.transcripts.workspace_session_ids(workspace_id):
            transcript = Transcript(
                self.data_root / "workspaces" / workspace_id / "sessions" / session_id / "events.jsonl",
            )
            try:
                for directory in (
                    self.data_root, self.data_root / "workspaces",
                    self.data_root / "workspaces" / workspace_id,
                    transcript.path.parent.parent, transcript.path.parent,
                ):
                    check_storage_directory(directory)
                if not stat.S_ISREG(transcript.path.lstat().st_mode):
                    continue
                metadata = self.transcripts.read_metadata(transcript)
            except (OSError, RuntimeError, ValueError):
                continue
            if not metadata:
                # Legacy sessions without meta.json use the first event timestamp
                # and transcript mtime; listing still reads only one event line.
                try:
                    fd = os.open(transcript.path, os.O_RDONLY | os.O_NOFOLLOW)
                    with os.fdopen(fd, encoding="utf-8") as stream:
                        first_line = stream.readline(65537)
                    if len(first_line) > 65536:
                        continue
                    first = json.loads(first_line)
                    created = first.get("timestamp")
                    if not isinstance(created, str):
                        continue
                    updated = datetime.fromtimestamp(transcript.path.stat().st_mtime, timezone.utc).isoformat()
                    metadata = {
                        "session_id": session_id, "title": "New conversation",
                        "created_at": created, "updated_at": updated,
                    }
                except (OSError, ValueError, TypeError, json.JSONDecodeError):
                    continue
            if metadata.get("session_id") != session_id:
                continue
            result.append(metadata)
        return result

    def delete(self, session_id: str) -> bool:
        with self._lock:
            self._ensure_idle(session_id)
            transcript = self.transcripts.find_session(session_id)
            if transcript is None:
                return False
            transcript.delete()
            return True

    def delete_workspace(self, workspace_id: str) -> list[str]:
        """Delete all app-owned workspace data after an all-or-nothing busy check."""
        with self._lock:
            session_ids = self.transcripts.workspace_session_ids(workspace_id)
            for session_id in session_ids:
                self._ensure_idle(session_id)
            self.transcripts.delete_workspace(workspace_id)
            return session_ids

    def clear_history(self, session_id: str) -> Session | None:
        """Clear conversation and context while retaining the session header."""
        with self._lock:
            self._ensure_idle(session_id)
            transcript = self.transcripts.find_session(session_id)
            session = self._replay(transcript, session_id)
            if session is None:
                return None
            assert transcript is not None
            session.messages = []
            session.context = None
            session.input_tokens = 0
            session.output_tokens = 0
            session.touch()
            transcript.reset(SessionEvent(
                type=SessionEventType.SESSION_STARTED, session_id=session.id,
                payload=self._header(session),
            ))
            self.transcripts.write_metadata(transcript, self._header(session))
            return session

    def update_model(self, session_id: str, model: str, provider: str | None = None) -> Session | None:
        with self._lock:
            self._ensure_idle(session_id)
            transcript = self.transcripts.find_session(session_id)
            session = self._replay(transcript, session_id)
            if session is None:
                return None
            selected_provider = provider or session.provider
            selected_model = provider_registry.normalize_model_id(selected_provider, model)
            session.provider = selected_provider
            session.model = selected_model
            session.context = None
            session.touch()
            self.save(session, handler=SessionEventHandler(transcript, session_id=session.id))
            return session

    def save(self, session: Session, *, handler: SessionEventHandler | None = None) -> None:
        """Record session metadata. Producers record message changes separately."""
        event = RuntimeEvent(
            type=SessionEventType.SESSION_UPDATED,
            data=session.model_dump(
                mode="json", include={"title", "title_generated", "provider", "model", "context", "input_tokens", "output_tokens", "updated_at"},
            ),
        )
        if handler is not None:
            handler.emit(event)
            self.transcripts.write_metadata(handler.transcript, self._header(session))
            return
        with self._lock:
            transcript = self.transcripts.find_session(session.id)
            if transcript is None:
                raise LookupError(session.id)
            SessionEventHandler(transcript, session_id=session.id).emit(event)
            self.transcripts.write_metadata(transcript, self._header(session))

    def _ensure_idle(self, session_id: str) -> None:
        if session_id in self._busy:
            raise SessionInUseError(session_id)

    @contextmanager
    def settings_update(self, session_id: str):
        """Serialize settings writes against runs and model metadata changes."""
        with self._lock:
            self._ensure_idle(session_id)
            if self.transcripts.find_session(session_id) is None:
                raise LookupError(session_id)
            yield

    @staticmethod
    def _header(session: Session) -> dict:
        return {
            **session.model_dump(
                mode="json", include={"title", "title_generated", "provider", "model", "workspace", "created_at", "updated_at"},
            ),
            "session_id": session.id,
        }
