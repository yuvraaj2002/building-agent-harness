"""Local context budgeting and prompt-guided Markdown compaction."""

import hashlib
import json
import math
import re
from collections.abc import Callable
from math import ceil
from pathlib import Path

from harness.enums import RoleEnum
from harness.memory import context_config
from harness.memory.context_compaction import ContextCompaction
from harness.prompts import SYSTEM_PROMPT
from harness.prompts.context_compaction_prompt import CONTEXT_COMPACTION_SYSTEM_PROMPT, CONTEXT_COMPACTION_USER_PROMPT
from harness.providers.model_adapter import ModelAdapter
from harness.providers.model_metadata import ModelMetadata
from harness.types import Message, TokenUsage, ToolCall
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


def cap_tool_output(
    content: str,
    max_chars: int | None,
    *,
    offloaded_path: str | Path | None = None,
    in_transcript: bool = False,
) -> str:
    """Cap oversized tool output with head/tail excerpts and an informative placeholder."""
    if max_chars is None or len(content) <= max_chars:
        return content
    half = max_chars // 2
    omitted = len(content) - 2 * half
    total_lines = len(content.splitlines())
    if in_transcript:
        note = "the full output remains in the transcript."
    elif offloaded_path is not None:
        note = f"full output saved to: {offloaded_path}"
    else:
        note = "full output was not saved."
    placeholder = f"[Tool output excerpt: {omitted} characters omitted ({total_lines} lines total); {note}]"
    head = content[:half]
    tail = content[-half:] if half > 0 else ""
    return f"{head}\n{placeholder}\n{tail}"


_OFFLOADED_PATH_RE = re.compile(r"full output saved to:\s*([^\]]+)")


def mask_stale_tool_outputs(
    messages: list[Message],
    *,
    hot_tail_messages: int = context_config.HOT_TAIL_MESSAGES,
    min_chars: int = context_config.MIN_MASKABLE_TOOL_OUTPUT_CHARS,
) -> list[Message]:
    """Return a copy of messages with stale consumed tool outputs replaced by placeholders."""
    last_assistant_idx = next(
        (idx for idx in range(len(messages) - 1, -1, -1) if messages[idx].role == RoleEnum.ASSISTANT),
        None,
    )
    if last_assistant_idx is None:
        return list(messages)

    protected_start = max(0, len(messages) - hot_tail_messages) if hot_tail_messages > 0 else len(messages)
    result: list[Message] = []
    for i, message in enumerate(messages):
        if (
            i < protected_start
            and i < last_assistant_idx
            and message.role == RoleEnum.TOOL
            and len(message.content) >= min_chars
        ):
            total_lines = len(message.content.splitlines())
            char_count = len(message.content)
            tool_name = message.name or "tool"
            match = _OFFLOADED_PATH_RE.search(message.content)
            if match is not None:
                offloaded_path = match.group(1).rstrip()
                placeholder = (
                    f"[Stale tool output omitted: {tool_name} "
                    f"({total_lines} lines, {char_count:,} chars); "
                    f"full output saved to: {offloaded_path}]"
                )
            else:
                placeholder = (
                    f"[Stale tool output omitted: {tool_name} "
                    f"({total_lines} lines, {char_count:,} chars)]"
                )
            result.append(message.model_copy(update={"content": placeholder}))
        else:
            result.append(message)
    return result


def _fingerprint(messages: list[Message], request_signature: str) -> str:
    wire = json.dumps(_message_data(messages), ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256((request_signature + "\n" + wire).encode()).hexdigest()


class ContextManager:
    """Budget active history and summarize completed prefixes using an injected model.

    Usage anchors are fingerprinted so changed history invalidates old estimates.
    The caller owns the summarizer's lifetime; this class never creates clients.
    """

    def __init__(
        self, metadata: ModelMetadata, *, summarizer: ModelAdapter | None = None,
        model: str | None = None, ratio: float = 0.80,
        near_threshold: tuple[float, float] = (0.75, 0.85),
        max_tool_output_chars: int | None = context_config.MAX_TOOL_OUTPUT_CHARS,
        tail_ratio: float = context_config.TAIL_PRESERVATION_RATIO,
    ) -> None:
        if not 0 < ratio <= 1:
            raise ValueError("Context compaction ratio must be between zero and one")
        if not 0 <= near_threshold[0] <= near_threshold[1] <= 1:
            raise ValueError("Exact-count band must be ordered within zero and one")
        if (max_tool_output_chars is not None
                and (type(max_tool_output_chars) is not int or max_tool_output_chars < 256)):
            raise ValueError("Tool output limit must be at least 256 characters or None")
        if not 0 <= tail_ratio < 1:
            raise ValueError("Tail preservation ratio must be at least zero and less than one")
        self.metadata = metadata
        self.ratio = ratio
        self.near_threshold = near_threshold
        self.summarizer = summarizer
        self.model = model
        self.max_tool_output_chars = max_tool_output_chars
        self.tail_ratio = tail_ratio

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

    def preview(self, messages: list[Message], context: ContextSnapshot) -> ContextCompaction | None:
        """Summarize a complete prefix within the configured compaction budget."""
        input_budget = (
            context.context_window * context_config.COMPACTION_PREVIEW_BUDGET_PERCENT // 100
            - context.reserved_output
        )
        if input_budget <= 0 or self.summarizer is None:
            return None
        tail_budget = math.floor(self.input_budget * self.tail_ratio)
        cut = self.select_prefix(messages, input_budget=input_budget, tail_budget=tail_budget)
        return self.compact(messages[:cut]) if cut else None

    def select_prefix(
        self,
        messages: list[Message],
        *,
        input_budget: int,
        tail_budget: int | None = None,
        count_tokens: Callable[[str], int] | None = None,
        system_prompt: str = CONTEXT_COMPACTION_SYSTEM_PROMPT,
    ) -> int:
        """Return the split index, or zero if no complete prefix fits.

        The budget is for input after reserving summary output. Prefix sizing is
        local by default and never requires a provider token-count endpoint.
        """
        if input_budget < 0:
            raise ValueError("Compaction input budget cannot be negative")
        if tail_budget is None:
            tail_budget = math.floor(self.input_budget * self.tail_ratio)
        if tail_budget < 0:
            raise ValueError("Tail preservation budget cannot be negative")

        boundaries: list[int] = []
        pending_tools: list[ToolCall] = []
        in_turn = False
        turn_complete = False

        def add_boundary(pos: int) -> None:
            if not boundaries or boundaries[-1] != pos:
                boundaries.append(pos)

        def match_pending_tool(message: Message) -> int | None:
            if message.tool_call_id is not None:
                for idx, call in enumerate(pending_tools):
                    if call.id == message.tool_call_id and (message.name is None or call.name == message.name):
                        return idx
                return None
            for idx, call in enumerate(pending_tools):
                if call.name == message.name:
                    return idx
            return None

        for index, message in enumerate(messages):
            if pending_tools:
                if message.role != RoleEnum.TOOL:
                    break
                matched = match_pending_tool(message)
                if matched is None:
                    break
                pending_tools.pop(matched)
                if not pending_tools:
                    turn_complete = True
                    add_boundary(index + 1)
            elif message.role == RoleEnum.USER:
                if in_turn:
                    if not turn_complete:
                        break
                    add_boundary(index)
                in_turn = True
                turn_complete = False
            elif message.role == RoleEnum.ASSISTANT:
                in_turn = True
                pending_tools.extend(message.tool_calls)
                turn_complete = not pending_tools
                if turn_complete and message.stop_reason is None:
                    add_boundary(index + 1)
            elif message.role == RoleEnum.TOOL:
                break

        fits_cache: dict[int, bool] = {}

        def prompt_fits(cut: int) -> bool:
            if cut in fits_cache:
                return fits_cache[cut]
            prompt = self._prompt_messages(messages[:cut], system_prompt)[0].content
            if count_tokens is not None:
                tokens = count_tokens(prompt)
            else:
                # Include the adapter's fixed instructions and message framing;
                # the summarizer has no tools or provider-specific replay state.
                wire = [{"role": "system", "content": SYSTEM_PROMPT}, {"role": "user", "content": prompt}]
                tokens = ceil(len(json.dumps(wire, ensure_ascii=False)) / 3.5)
            if tokens < 0:
                raise ValueError("Rendered prompt token count cannot be negative")
            fits = tokens <= input_budget
            fits_cache[cut] = fits
            return fits

        if tail_budget > 0:
            for cut in reversed(boundaries):
                if cut < len(messages) and estimate_delta_tokens(messages[cut:]) >= tail_budget and prompt_fits(cut):
                    return cut

        for cut in reversed(boundaries):
            if prompt_fits(cut):
                return cut
        return 0

    def compact(
        self,
        messages: list[Message],
        *,
        system_prompt: str = CONTEXT_COMPACTION_SYSTEM_PROMPT,
    ) -> ContextCompaction:
        if self.summarizer is None:
            raise RuntimeError("Context summarizer is unavailable")
        prompt_messages = self._prompt_messages(messages, system_prompt)
        response = self.summarizer.generate(prompt_messages, model=self.model, tools=False)
        if response.stop_reason or response.tool_calls or not response.content.strip():
            raise RuntimeError("Context compaction did not return a complete text summary")
        return ContextCompaction(
            summarized_through_message_index=len(messages) - 1,
            text=response.content.strip(),
        )

    def _prompt_messages(
        self, messages: list[Message], system_prompt: str = CONTEXT_COMPACTION_SYSTEM_PROMPT,
    ) -> list[Message]:
        if not messages:
            raise ValueError("Context compaction requires at least one message")

        transcript = []
        for index, message in enumerate(messages):
            entry = {
                "index": index,
                **message.model_dump(
                    mode="json",
                    include={"role", "content", "name", "tool_calls", "skipped_tool_calls", "stop_reason"},
                    exclude_defaults=True,
                ),
            }
            content = message.content
            if message.role == RoleEnum.TOOL:
                entry["content"] = cap_tool_output(
                    content, self.max_tool_output_chars, in_transcript=True,
                )
            transcript.append(entry)
        prompt = CONTEXT_COMPACTION_USER_PROMPT.format(
            last_index=len(messages) - 1,
            messages=json.dumps(transcript, ensure_ascii=False),
        )
        return [Message(role=RoleEnum.USER, content=f"{system_prompt}\n\n{prompt}")]
