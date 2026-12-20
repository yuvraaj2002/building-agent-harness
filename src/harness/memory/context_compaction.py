"""Generate text summaries for session-only context compaction."""

import json
from collections import deque
from collections.abc import Callable
from math import ceil

import httpx
from pydantic import BaseModel, Field

from harness.enums import RoleEnum
from harness.prompts import SYSTEM_PROMPT
from harness.prompts.context_compaction_prompt import (
    CONTEXT_COMPACTION_MESSAGE_TEMPLATE,
    CONTEXT_COMPACTION_SYSTEM_PROMPT,
    CONTEXT_COMPACTION_USER_PROMPT,
)
from harness.providers.model_adapter import ModelAdapter
from harness.types.message import Message


class ContextCompaction(BaseModel):
    """Summary of an older transcript prefix for continuing the same session."""

    summarized_through_message_index: int = Field(
        ge=0,
        description="Highest zero-based message index included in the compacted prefix.",
    )
    text: str = Field(min_length=1, description="Prompt-guided session summary.")

    def to_text(self) -> str:
        """Wrap model text with the application-controlled coverage boundary."""
        return CONTEXT_COMPACTION_MESSAGE_TEMPLATE.format(
            last_index=self.summarized_through_message_index,
            sections=self.text,
        ).rstrip()


class ContextCompactor:
    """Summarize a caller-selected transcript prefix through normal generation.

    A structured_summarizer is an optional application integration, not a
    provider requirement. It returns a ContextCompaction-compatible value and
    signals unsupported output modes with NotImplementedError. Parse/schema
    errors and explicit unsupported-format HTTP errors fall back to Markdown;
    authentication and transport errors propagate.
    """

    def __init__(
        self, engine: ModelAdapter, *, model: str,
        max_tool_output_chars: int | None = 12_000,
        prefer_structured: bool = False,
        structured_summarizer: Callable[[list[Message], str], object] | None = None,
    ) -> None:
        if (max_tool_output_chars is not None
                and (type(max_tool_output_chars) is not int or max_tool_output_chars < 256)):
            raise ValueError("Tool output limit must be at least 256 characters or None")
        self.engine = engine
        self.model = model
        self.max_tool_output_chars = max_tool_output_chars
        # An opt-in integration may parse fields for its own UI/metrics. Normal
        # providers need only generate text; this is not a provider protocol API.
        self.prefer_structured = prefer_structured
        self.structured_summarizer = structured_summarizer

    def select_prefix(
        self,
        messages: list[Message],
        *,
        input_budget: int,
        count_tokens: Callable[[str], int] | None = None,
        system_prompt: str = CONTEXT_COMPACTION_SYSTEM_PROMPT,
    ) -> int:
        """Return the split index, or zero if no complete prefix fits.

        The budget is for input after reserving summary output. Prefix sizing is
        local by default and never requires a provider token-count endpoint.
        """
        if input_budget < 0:
            raise ValueError("Compaction input budget cannot be negative")

        boundaries: list[int] = []
        pending_tools: deque[str] = deque()
        in_turn = False
        turn_complete = False
        for index, message in enumerate(messages):
            if pending_tools:
                if message.role != RoleEnum.TOOL or message.name != pending_tools[0]:
                    break
                pending_tools.popleft()
            elif message.role == RoleEnum.USER:
                if in_turn:
                    if not turn_complete:
                        break
                    boundaries.append(index)
                in_turn = True
                turn_complete = False
            elif message.role == RoleEnum.ASSISTANT and in_turn:
                pending_tools.extend(call.name for call in message.tool_calls)
                turn_complete = not pending_tools
            elif message.role == RoleEnum.TOOL:
                break

        else:
            # An on-demand request can end directly after a completed reply.
            if turn_complete and messages[-1].role == RoleEnum.ASSISTANT and messages[-1].stop_reason is None:
                boundaries.append(len(messages))

        for cut in reversed(boundaries):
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
            if tokens <= input_budget:
                return cut
        return 0

    def compact(
        self,
        messages: list[Message],
        *,
        system_prompt: str = CONTEXT_COMPACTION_SYSTEM_PROMPT,
    ) -> ContextCompaction:
        prompt_messages = self._prompt_messages(messages, system_prompt)
        metadata = getattr(self.engine, "metadata", None)
        if (self.prefer_structured and self.structured_summarizer is not None
                and getattr(metadata, "supports_structured_output", False)):
            try:
                summary = ContextCompaction.model_validate(self.structured_summarizer(prompt_messages, self.model))
                if not summary.text.strip():
                    raise ValueError("Empty structured summary")
                return summary.model_copy(update={
                    "summarized_through_message_index": len(messages) - 1,
                    "text": summary.text.strip(),
                })
            except httpx.HTTPStatusError as exc:
                if not self._unsupported_structured_mode(exc.response):
                    raise
            except (ValueError, TypeError, NotImplementedError):
                # A schema integration must not make session continuity depend on
                # schema support. Retry through the ordinary Markdown completion.
                pass
        response = self.engine.generate(prompt_messages, model=self.model)
        if response.stop_reason or response.tool_calls or not response.content.strip():
            raise RuntimeError("Context compaction did not return a complete text summary")
        return ContextCompaction(
            summarized_through_message_index=len(messages) - 1,
            text=response.content.strip(),
        )

    @staticmethod
    def _unsupported_structured_mode(response: httpx.Response) -> bool:
        # An absent optional endpoint is unsupported. For validation errors,
        # require evidence that the rejected input was the output format.
        if response.status_code == 404:
            return True
        if response.status_code not in {400, 422}:
            return False
        try:
            description = response.text.lower()
        except httpx.ResponseNotRead:
            return False
        has_format = any(field in description for field in (
            "response_format", "json_schema", "json schema", "structured_output", "structured output",
        ))
        rejected_format = any(reason in description for reason in (
            "unsupported", "not support", "not available", "not allowed", "invalid", "unknown", "unrecognized",
        ))
        return has_format and rejected_format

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
            limit = self.max_tool_output_chars
            if message.role == RoleEnum.TOOL and limit is not None and len(content) > limit:
                half = limit // 2
                omitted = len(content) - 2 * half
                entry["content"] = (
                    f"{content[:half]}\n[Tool output excerpt: {omitted} characters omitted; "
                    f"the full output remains in the transcript.]\n{content[-half:]}"
                )
            transcript.append(entry)
        prompt = CONTEXT_COMPACTION_USER_PROMPT.format(
            last_index=len(messages) - 1,
            messages=json.dumps(transcript, ensure_ascii=False),
        )
        return [Message(role=RoleEnum.USER, content=f"{system_prompt}\n\n{prompt}")]
