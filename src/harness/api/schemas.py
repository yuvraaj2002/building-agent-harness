from pydantic import BaseModel, Field

from harness.runtime import DEFAULT_MAX_STEPS, DEFAULT_MAX_RUN_SECONDS


class CreateSessionRequest(BaseModel):
    """Body for POST /sessions."""

    repo: str | None = Field(
        default=None,
        description="Optional workspace root path (same idea as CLI --repo).",
    )
    model: str | None = Field(
        default=None,
        description="Optional model label stored on the session (e.g. qwen3:4b).",
    )


class CreateMessageRequest(BaseModel):
    """Body for POST /sessions/{id}/messages."""

    max_steps: int = Field(default=DEFAULT_MAX_STEPS, ge=1, strict=True, description="Maximum model calls for this user turn.")
    max_run_seconds: float = Field(
        default=DEFAULT_MAX_RUN_SECONDS, gt=0, allow_inf_nan=False, strict=True,
        description="Overall orchestration deadline in seconds for this user turn.",
    )
    content: str = Field(min_length=1, description="User prompt to append and run.")

