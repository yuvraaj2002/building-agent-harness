"""Validated user settings models."""

from pydantic import BaseModel, ConfigDict, Field

from harness.runtime import DEFAULT_MAX_RUN_SECONDS, DEFAULT_MAX_STEPS


class AgentSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    max_steps: int = Field(default=DEFAULT_MAX_STEPS, ge=1, strict=True)
    max_run_seconds: float = Field(default=DEFAULT_MAX_RUN_SECONDS, gt=0, allow_inf_nan=False, strict=True)


class HarnessSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    agent: AgentSettings = Field(default_factory=AgentSettings)
