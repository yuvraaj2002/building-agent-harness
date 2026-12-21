"""Request and response models for session operations."""

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from harness.memory.context_compaction import ContextCompaction
from harness.providers.registry import provider_registry
from harness.types import Session
from harness.types.context import ContextSnapshot


class CreateSessionRequest(BaseModel):
    """Body for POST /sessions."""

    provider: Literal["openrouter", "deepseek", "groq", "ollama"] = Field(
        description="Provider for this session.",
    )
    model: str = Field(min_length=1, max_length=200, description="Provider model ID.")
    workspace_path: str = Field(min_length=1, max_length=4096, description="Resolved workspace directory.")

    @model_validator(mode="after")
    def normalize_setup(self):
        self.model = provider_registry.normalize_model_id(self.provider, self.model.strip())
        return self


class CreateMessageRequest(BaseModel):
    """Body for POST /sessions/{id}/messages."""

    model_config = ConfigDict(extra="forbid")

    content: str = Field(min_length=1, description="User prompt to append and run.")
    provider: Literal["openrouter", "deepseek", "groq", "ollama"] | None = Field(
        default=None, description="Optional provider override for this turn.",
    )
    model: str | None = Field(
        default=None, min_length=1, max_length=200, description="Optional model override for this turn.",
    )
    skill_names: list[Annotated[str, Field(min_length=1, max_length=64)]] = Field(
        default_factory=list, max_length=3, description="Up to three skills to load for this turn.",
    )


class UpdateSessionRequest(BaseModel):
    """Body for PATCH /sessions/{session_id}."""

    provider: Literal["openrouter", "deepseek", "groq", "ollama"] | None = None
    model: str = Field(min_length=1, max_length=200, description="Model ID for the selected provider.")


class CompactSessionResponse(BaseModel):
    success: Literal[True] = True
    before: ContextSnapshot
    after: ContextSnapshot
    summary: ContextCompaction
    session: Session
