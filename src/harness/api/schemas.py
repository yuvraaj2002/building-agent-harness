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
