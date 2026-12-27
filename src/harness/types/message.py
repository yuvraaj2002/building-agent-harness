from datetime import datetime, timezone
from typing import Literal

from pydantic import BaseModel, Field

from harness.enums import RoleEnum
from harness.types.tool_call import ToolCall
from harness.types.token_usage import TokenUsage


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


class ProviderContinuation(BaseModel):
    version: Literal[1] = 1
    provider: str
    model: str
    data: dict[str, object]


class Message(BaseModel):
    """One turn in the conversation passed through the harness."""

    role: RoleEnum
    provider: str | None = Field(default=None, description="Provider that generated this reply; unknown for legacy messages.")
    model: str | None = Field(default=None, description="Model ID used to generate this reply; unknown for legacy messages.")
    content: str = Field(default="", description="Text body; may be empty for tool-only assistant turns.")
    name: str | None = Field(
        default=None,
        description="Tool name on TOOL turns; unused for other roles.",
    )
    tool_call_id: str | None = Field(
        default=None,
        description="Tool call id on TOOL turns when recorded; optional for legacy messages.",
    )
    tool_calls: list[ToolCall] = Field(
        default_factory=list,
        description="Tool invocations proposed on assistant turns; empty for other roles.",
    )
    skipped_tool_calls: list[ToolCall] = Field(
        default_factory=list,
        description="Proposals not executed because the model step budget was exhausted.",
    )
    provider_continuation: ProviderContinuation | None = Field(default=None, exclude=True, repr=False)
    usage: TokenUsage | None = None
    run_usage: TokenUsage | None = None
    stop_reason: str | None = None
    compaction_preview: str | None = Field(default=None, description="Summary saved at a compaction pause for display and later model input.")
    compaction_preview_status: Literal["completed", "failed"] | None = None
    steps_used: int | None = Field(default=None, ge=0, description="Model calls used when a run stops at a budget.")
    created_at: datetime = Field(
        default_factory=_utc_now,
        description="UTC time this message was created.",
    )
