from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Literal
from uuid import uuid4

from pydantic import BaseModel, Field

SessionEventType = Literal[
    "session_started", "user_message", "assistant_message", "message_updated",
    "run_started", "budget_exhausted", "run_timeout", "thinking",
    "tool_call", "tool_result", "assistant", "done", "error",
    "context_updated", "compaction_required", "compaction_started", "compaction_completed", "compaction_failed",
]
RuntimeEventType = SessionEventType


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
