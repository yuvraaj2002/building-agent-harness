from typing import Literal

from pydantic import BaseModel, Field, computed_field

from harness.memory import context_config


class ContextSnapshot(BaseModel):
    """One model-request footprint, never cumulative session billing usage."""

    model: str
    context_window: int = Field(gt=0)
    requested_context_window: int = Field(default=context_config.CONTEXT_WINDOW, gt=0)
    input_tokens: int = Field(ge=0)
    output_tokens: int = Field(default=0, ge=0)
    # Retained for historical snapshots and existing API consumers.
    reserved_output: int = Field(default=0, ge=0)
    threshold_tokens: int = Field(gt=0)
    measurement: Literal["preflight", "last_call"] = "preflight"
    count_source: str = "provider_request_estimate"
    # Baseline for the next request, distinct from cumulative billing usage.
    last_turn_total_tokens: int | None = Field(default=None, ge=0)
    request_fingerprint: str | None = None
    compaction_required: bool = False
    # Accept the previous reason when loading historical session snapshots.
    reason: Literal["occupancy_threshold", "input_budget_exceeded"] | None = None

    @computed_field
    @property
    def used_tokens(self) -> int:
        return self.input_tokens + self.output_tokens

    @computed_field
    @property
    def occupancy_percent(self) -> float:
        return 100 * self.used_tokens / self.context_window

    @computed_field
    @property
    def max_input_tokens(self) -> int:
        """Largest input below the trigger; the threshold already reserves output."""
        return max(0, self.threshold_tokens - 1)
