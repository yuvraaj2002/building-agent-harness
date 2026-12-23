"""HTTP models for the context router."""

from pydantic import BaseModel, Field

from harness.types.context import ContextSnapshot


class SessionContextResponse(BaseModel):
    context_window: int | None = Field(description="Last verified effective context window in tokens.")
    cumulative_input_tokens: int = Field(description="Reported input tokens across all calls in the session.")
    cumulative_output_tokens: int = Field(description="Reported output tokens across all calls in the session.")
    model: str | None
    compaction_suggested: bool | None = Field(description="Compaction decision from the last saved check.")
