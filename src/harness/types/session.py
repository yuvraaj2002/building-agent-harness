from datetime import datetime, timezone

from pydantic import BaseModel, Field, computed_field

from harness.types.message import Message
from harness.types.context import ContextSnapshot


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


class Session(BaseModel):
    """Running conversation the harness advances turn by turn."""

    id: str = Field(description="Stable session identifier.")
    messages: list[Message] = Field(
        default_factory=list,
        description="Ordered conversation history for this session.",
    )
    created_at: datetime = Field(
        default_factory=_utc_now,
        description="UTC time the session was created.",
    )
    updated_at: datetime = Field(
        default_factory=_utc_now,
        description="UTC time of the last message append or metadata change.",
    )
    provider: str = Field(
        default="deepseek",
        description="Provider integration selected for subsequent model calls.",
    )
    model: str | None = Field(
        default=None,
        description="Model ID selected for subsequent model calls.",
    )
    workspace: str | None = Field(
        default=None,
        description="Workspace root path string when file tools are bound (--repo).",
    )
    source_repo: str | None = Field(default=None, description="Original repository root; null for legacy or unbound sessions.")
    baseline_sha: str | None = Field(default=None, description="Exact commit used to create this session's worktree.")
    context: ContextSnapshot | None = None
    input_tokens: int = Field(
        default=0,
        ge=0,
        description="Cumulative prompt/input tokens reported for this session (0 until providers fill it).",
    )
    output_tokens: int = Field(
        default=0,
        ge=0,
        description="Cumulative completion/output tokens reported for this session (0 until providers fill it).",
    )

    @computed_field  # type: ignore[prop-decorator]
    @property
    def total_tokens(self) -> int:
        """input_tokens + output_tokens."""
        return self.input_tokens + self.output_tokens

    def touch(self) -> None:
        """Bump updated_at to now (call when messages or usage change)."""
        self.updated_at = _utc_now()

    def append_message(self, message: Message) -> Message:
        """Append a message and refresh updated_at."""
        self.messages.append(message)
        self.touch()
        return message

    def add_usage(self, *, input_tokens: int = 0, output_tokens: int = 0) -> None:
        """Accumulate token usage when a provider reports it."""
        if input_tokens < 0 or output_tokens < 0:
            raise ValueError("token counts must be non-negative")
        self.input_tokens += input_tokens
        self.output_tokens += output_tokens
        self.touch()
