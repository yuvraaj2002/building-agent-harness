"""Request and response models for session operations."""

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

from harness.memory.context_compaction import ContextCompaction
from harness.types import Session
from harness.types.context import ContextSnapshot


class CreateSessionRequest(BaseModel):
    """Request a new session in a registered workspace namespace."""

    model_config = ConfigDict(extra="forbid")

    workspace_id: str = Field(
        min_length=1, max_length=128,
        description="Registered workspace ID. The API creates and returns the new session ID.",
    )


class CreateMessageRequest(BaseModel):
    """Body for POST /sessions/{id}/messages."""

    model_config = ConfigDict(extra="forbid")

    content: str = Field(min_length=1, description="User prompt to append and run.")
    skill_names: list[Annotated[str, Field(min_length=1, max_length=64)]] = Field(
        default_factory=list, max_length=3, description="Up to three skills to load for this turn.",
    )


class CompactSessionResponse(BaseModel):
    success: Literal[True] = True
    before: ContextSnapshot
    after: ContextSnapshot
    summary: ContextCompaction
    session: Session
