from pydantic import BaseModel, Field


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

    max_steps: int = Field(default=20, ge=1, strict=True, description="Maximum model calls for this user turn.")
    content: str = Field(min_length=1, description="User prompt to append and run.")

