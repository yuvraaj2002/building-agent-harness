"""Local request budgeting; cumulative session billing never enters this module."""

import hashlib
import json
import math
from collections.abc import Callable

from harness.enums import RoleEnum
from harness.providers.model_metadata import ModelMetadata
from harness.types import Message, TokenUsage
from harness.types.context import ContextSnapshot


def _message_data(messages: list[Message]) -> list[dict]:
    data = []
    for message in messages:
        entry = message.model_dump(
            mode="json", include={"role", "content", "name", "tool_calls", "skipped_tool_calls", "stop_reason"},
            exclude_defaults=True,
        )
        # Private continuation can also occupy model context.
        if message.provider_continuation is not None:
            entry["continuation"] = message.provider_continuation.model_dump(mode="json")
        data.append(entry)
    return data


def estimate_delta_tokens(messages: list[Message]) -> int:
    """Include message framing, tool arguments/results, and private replay data."""
    if not messages:
        return 0
    wire = json.dumps(_message_data(messages), ensure_ascii=False, separators=(",", ":"))
    return math.ceil(len(wire) / 3.5)


def _fingerprint(messages: list[Message], request_signature: str) -> str:
    wire = json.dumps(_message_data(messages), ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256((request_signature + "\n" + wire).encode()).hexdigest()


class ContextBudget:
    """Estimate the next input from a verified, unchanged last-response anchor.

    The fingerprint is persisted in ContextSnapshot, so restart is safe. Changed
    history, system instructions, tools, or route invalidate the anchor. Missing
    usage falls back to estimating the full request rather than guessing zero.
    """

    def __init__(
        self, metadata: ModelMetadata, *, ratio: float = 0.80,
        near_threshold: tuple[float, float] = (0.75, 0.85),
    ) -> None:
        if not 0 < ratio <= 1:
            raise ValueError("Context compaction ratio must be between zero and one")
        if not 0 <= near_threshold[0] <= near_threshold[1] <= 1:
            raise ValueError("Exact-count band must be ordered within zero and one")
        self.metadata = metadata
        self.ratio = ratio
        self.near_threshold = near_threshold

    @property
    def input_budget(self) -> int:
        return max(0, self.metadata.context_window - self.metadata.max_output_tokens)

    @property
    def threshold(self) -> int:
        return max(1, math.ceil(self.input_budget * self.ratio))

    def near_limit(self, input_tokens: int) -> bool:
        low, high = self.near_threshold
        return low * self.input_budget <= input_tokens <= high * self.input_budget

    def snapshot(self, input_tokens: int, *, model: str, source: str) -> ContextSnapshot:
        return ContextSnapshot(
            model=model, context_window=self.metadata.context_window,
            requested_context_window=self.metadata.context_window,
            input_tokens=input_tokens, reserved_output=self.metadata.max_output_tokens,
            threshold_tokens=self.threshold, count_source=source,
            compaction_required=input_tokens >= self.threshold,
            reason="occupancy_threshold" if input_tokens >= self.threshold else None,
        )

    def estimate(
        self, history: list[Message], *, model: str, previous: ContextSnapshot | None = None,
        request_signature: str = "", full_estimate: Callable[[], int] | None = None,
    ) -> ContextSnapshot:
        last_index = next((i for i in range(len(history) - 1, -1, -1)
                           if history[i].role == RoleEnum.ASSISTANT), None)
        if last_index is not None and previous is not None:
            last = history[last_index]
            usage = last.usage
            if (previous.model == model and previous.measurement == "last_call"
                    and usage is not None and usage.complete
                    and previous.last_turn_total_tokens == usage.total_tokens
                    and previous.request_fingerprint == _fingerprint(history[:last_index + 1], request_signature)):
                total = usage.total_tokens + estimate_delta_tokens(history[last_index + 1:])
                snapshot = self.snapshot(total, model=model, source="last_response_plus_local_delta")
                return snapshot.model_copy(update={"last_turn_total_tokens": usage.total_tokens})
        total = full_estimate() if full_estimate is not None else estimate_delta_tokens(history)
        if type(total) is not int or total < 0:
            raise ValueError("Local prompt estimate must be a non-negative integer")
        return self.snapshot(total, model=model, source="local_full_request_estimate")

    def record(
        self, history: list[Message], usage: TokenUsage, *, model: str, request_signature: str = "",
    ) -> ContextSnapshot:
        if not usage.complete:
            raise ValueError("A usage anchor requires complete provider counts")
        snapshot = self.snapshot(usage.input_tokens, model=model, source="provider_reported_usage")
        total = usage.total_tokens
        return snapshot.model_copy(update={
            "output_tokens": usage.output_tokens, "measurement": "last_call", "reserved_output": 0,
            "last_turn_total_tokens": total,
            "request_fingerprint": _fingerprint(history, request_signature),
            "compaction_required": total >= self.threshold,
            "reason": "occupancy_threshold" if total >= self.threshold else None,
        })
