from __future__ import annotations

import threading
from collections.abc import Callable

from harness.events import RuntimeEvent, SessionEvent
from harness.session_events.transcript import Transcript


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
            transient = event.type in {"thinking", "assistant"} and "delta" in event.data
            if not transient:
                tool_id = event.data.get("tool_call_id")
                if event.type == "tool_call":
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
        if event.type in {"session_started", "user_message", "message_updated"}:
            return None
        if event.type == "assistant_message":
            if event.data.get("final_response"):
                return RuntimeEvent(type="assistant", data={"content": event.data["message"]["content"]})
            return None
        if event.type == "tool_result":
            # Complete message snapshots are for persistence, not the SSE contract.
            return RuntimeEvent(type=event.type, data={
                key: value for key, value in event.data.items() if key not in {"message", "message_index"}
            })
        return event

    def finish_error(self, error: BaseException, done_payload: dict) -> None:
        """Record ordinary errors; bypass broken recording only for emergency delivery."""
        events = [RuntimeEvent(type="error", data={"message": str(error)}),
                  RuntimeEvent(type="done", data=done_payload)]
        for event in events:
            try:
                self.emit(event)
            except TranscriptRecordingError as exc:
                # The transcript cannot record its own failure. Report that explicitly.
                if self.forward is not None:
                    self.forward(RuntimeEvent(type="error", data={
                        "message": str(exc), "code": "transcript_recording_failed",
                    }))
                    self.forward(RuntimeEvent(type="done", data=done_payload))
                break
