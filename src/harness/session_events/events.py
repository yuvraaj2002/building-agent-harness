from __future__ import annotations

import threading
from collections.abc import Callable
from datetime import datetime, timezone
from enum import StrEnum
from typing import TYPE_CHECKING, Any, Literal
from uuid import uuid4

from pydantic import BaseModel, Field

if TYPE_CHECKING:
    from harness.session_events.transcript import Transcript


class SessionEventType(StrEnum):
    """Event names shared by the runtime, transcripts, and SSE."""

    SESSION_STARTED = "session_started"
    SESSION_IMPORTED = "session_imported"
    SESSION_UPDATED = "session_updated"
    USER_MESSAGE = "user_message"
    ASSISTANT_MESSAGE = "assistant_message"
    MESSAGE_UPDATED = "message_updated"
    RUN_STARTED = "run_started"
    BUDGET_EXHAUSTED = "budget_exhausted"
    RUN_TIMEOUT = "run_timeout"
    THINKING = "thinking"
    TOOL_CALL = "tool_call"
    TOOL_RESULT = "tool_result"
    ASSISTANT = "assistant"
    DONE = "done"
    ERROR = "error"
    CONTEXT_UPDATED = "context_updated"
    COMPACTION_REQUIRED = "compaction_required"
    COMPACTION_STARTED = "compaction_started"
    COMPACTION_COMPLETED = "compaction_completed"
    COMPACTION_FAILED = "compaction_failed"


class RuntimeEvent(BaseModel):
    """Producer event; the session handler adds persistence metadata."""

    type: SessionEventType
    data: dict[str, Any] = Field(default_factory=dict)


class SessionEvent(BaseModel):
    """Shared durable event envelope. Streaming deltas use it only in transit."""

    schema_version: Literal[1] = 1
    event_id: str = Field(default_factory=lambda: str(uuid4()))
    timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    session_id: str | None = None  # Optional for existing v1 transcripts.
    run_id: str | None = None
    turn_id: str | None = None
    tool_call_id: str | None = None
    type: SessionEventType
    payload: dict[str, Any] = Field(default_factory=dict)


class TranscriptRecordingError(RuntimeError):
    """A durable event could not be recorded; no further normal events are accepted."""


class SessionEventHandler:
    """Serialize recording and UI forwarding for one session/run."""

    def __init__(
        self, transcript: Transcript, *, session_id: str,
        run_id: str | None = None, forward: Callable[[RuntimeEvent], None] | None = None,
    ) -> None:
        self.transcript = transcript
        self.session_id = session_id
        self.run_id = run_id
        self.forward = forward
        self._lock = threading.Lock()
        self.failed = False
        self._failure: TranscriptRecordingError | None = None

    def emit(self, event: RuntimeEvent) -> None:
        with self._lock:
            if self.failed:
                assert self._failure is not None
                raise self._failure
            # Snapshot mutable message/tool dictionaries at emission time.
            event = event.model_copy(deep=True)
            transient = event.type in {SessionEventType.THINKING, SessionEventType.ASSISTANT} and "delta" in event.data
            if not transient:
                tool_id = event.data.get("tool_call_id")
                if event.type == SessionEventType.TOOL_CALL:
                    tool_id = event.data.get("id")
                record = SessionEvent(
                    type=event.type, session_id=self.session_id, run_id=self.run_id,
                    turn_id=self.run_id, tool_call_id=tool_id, payload=event.data,
                )
                try:
                    self.transcript.append(record)
                except Exception as exc:
                    self.failed = True
                    self._failure = TranscriptRecordingError(f"Transcript recording failed: {exc}")
                    raise self._failure from exc
            ui_event = self.to_ui_event(event)
            if self.forward is not None and ui_event is not None:
                self.forward(ui_event)

    @staticmethod
    def to_ui_event(event: RuntimeEvent) -> RuntimeEvent | None:
        if event.type == SessionEventType.USER_MESSAGE and event.data.get("source") == "steer":
            return event
        if event.type in {
            SessionEventType.SESSION_STARTED,
            SessionEventType.SESSION_IMPORTED,
            SessionEventType.SESSION_UPDATED,
            SessionEventType.USER_MESSAGE,
            SessionEventType.MESSAGE_UPDATED,
        }:
            return None
        if event.type == SessionEventType.ASSISTANT_MESSAGE:
            if event.data.get("final_response"):
                return RuntimeEvent(type=SessionEventType.ASSISTANT, data={"content": event.data["message"]["content"]})
            return None
        if event.type == SessionEventType.TOOL_RESULT:
            # Complete message snapshots are for persistence, not the SSE contract.
            return RuntimeEvent(type=event.type, data={
                key: value for key, value in event.data.items() if key not in {"message", "message_index"}
            })
        return event

    def finish_error(self, error: BaseException, done_payload: dict) -> None:
        """Record ordinary errors; bypass broken recording only for emergency delivery."""
        events = [RuntimeEvent(type=SessionEventType.ERROR, data={"message": str(error)}),
                  RuntimeEvent(type=SessionEventType.DONE, data=done_payload)]
        for event in events:
            try:
                self.emit(event)
            except TranscriptRecordingError as exc:
                # The transcript cannot record its own failure. Report that explicitly.
                if self.forward is not None:
                    self.forward(RuntimeEvent(type=SessionEventType.ERROR, data={
                        "message": str(exc), "code": "transcript_recording_failed",
                    }))
                    self.forward(RuntimeEvent(type=SessionEventType.DONE, data=done_payload))
                break
