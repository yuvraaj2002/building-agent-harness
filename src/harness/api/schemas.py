from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator

from harness.memory.context_compaction import ContextCompaction
from harness.providers import DEFAULT_MODEL
from harness.runtime import DEFAULT_MAX_STEPS, DEFAULT_MAX_RUN_SECONDS
from harness.types import Session
from harness.types.context import ContextSnapshot


def _supported_model(value: str | None) -> str | None:
    if value is None:
        return None
    if value.strip().removesuffix(":latest").casefold() != DEFAULT_MODEL.removesuffix(":latest").casefold():
        raise ValueError(f"Only {DEFAULT_MODEL} is currently supported.")
    return DEFAULT_MODEL


class CreateSessionRequest(BaseModel):
    """Body for POST /sessions."""

    provider: Literal["ollama"] = Field(
        default="ollama", description="Provider integration used for this session.",
    )
    repo: str | None = Field(
        default=None, min_length=1, max_length=4096,
        description="Optional source repository path. A detached worktree is created from baseline_sha.",
    )
    model: str | None = Field(
        default=None,
        description=f"Optional model label; currently only {DEFAULT_MODEL} is supported.",
    )

    @field_validator("model")
    @classmethod
    def validate_model(cls, value: str | None) -> str | None:
        return _supported_model(value)

    baseline_sha: str | None = Field(
        default=None, pattern=r"^(?:[0-9a-f]{40}|[0-9a-f]{64})$",
        description="Full inspected commit SHA; required when repo is supplied.",
    )
    exclude_local_changes: bool = Field(
        default=False, strict=True,
        description="Explicit acknowledgment that staged, unstaged and untracked changes are excluded.",
    )

    @model_validator(mode="after")
    def validate_baseline(self):
        if self.repo is not None and self.baseline_sha is None:
            raise ValueError("baseline_sha is required with repo; inspect the workspace first")
        if self.repo is None and (self.baseline_sha is not None or self.exclude_local_changes):
            raise ValueError("baseline_sha and exclusion approval require repo")
        return self


class CreateMessageRequest(BaseModel):
    """Body for POST /sessions/{id}/messages."""

    max_steps: int = Field(default=DEFAULT_MAX_STEPS, ge=1, strict=True, description="Maximum model calls for this user turn.")
    max_run_seconds: float = Field(
        default=DEFAULT_MAX_RUN_SECONDS, gt=0, allow_inf_nan=False, strict=True,
        description="Overall orchestration deadline in seconds for this user turn.",
    )
    content: str = Field(min_length=1, description="User prompt to append and run.")
    skill_name: str | None = Field(
        default=None, min_length=1, max_length=64, description="Optional skill to load for this user turn.",
    )


class UpdateSessionModelRequest(BaseModel):
    """Body for PATCH /sessions/{session_id}/model."""

    model: str = Field(min_length=1, max_length=200, description="Ollama model ID for subsequent queries.")

    @field_validator("model")
    @classmethod
    def validate_model(cls, value: str) -> str:
        return _supported_model(value) or DEFAULT_MODEL


class CompactSessionResponse(BaseModel):
    success: Literal[True] = True
    before: ContextSnapshot
    after: ContextSnapshot
    summary: ContextCompaction
    session: Session


class SessionContextResponse(BaseModel):
    context_window: int | None = Field(description="Last verified effective context window in tokens.")
    cumulative_input_tokens: int = Field(description="Reported input tokens across all calls in the session.")
    cumulative_output_tokens: int = Field(description="Reported output tokens across all calls in the session.")
    model: str
    compaction_suggested: bool | None = Field(description="Compaction decision from the last saved check.")


class ModelContext(BaseModel):
    model: str
    active_context_length: int | None = None
    model_context_length: int | None = None
    status: Literal["loaded", "not_loaded", "unavailable"]


class HealthResponse(BaseModel):
    status: str = Field(description="Liveness marker for the API process.")


class InspectWorkspaceRequest(BaseModel):
    path: str = Field(min_length=1, max_length=4096)
