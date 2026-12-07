from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

RuntimeEventType = Literal[
    "run_started",
    "budget_exhausted",
    "run_timeout",
    "thinking",
    "tool_call",
    "tool_result",
    "assistant",
    "done",
    "error",
]


class RuntimeEvent(BaseModel):
    """One SSE-facing event emitted during AgentRuntime.advance."""

    type: RuntimeEventType
    data: dict[str, Any] = Field(default_factory=dict)
