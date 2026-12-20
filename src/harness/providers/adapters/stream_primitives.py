"""Provider-neutral primitives for parsing SSE and assembling streamed tool calls."""

import json
from collections.abc import Iterator
from dataclasses import dataclass, field

from harness.providers.errors import ContextLengthExceeded, is_context_length_error
from harness.types import ToolCall


def _count(value: object) -> int | None:
    return value if type(value) is int and value >= 0 else None


def _sse_data(lines: Iterator[str]) -> Iterator[str]:
    data: list[str] = []
    for line in lines:
        if not line:
            if data:
                yield "\n".join(data)
                data.clear()
        elif line.startswith("data:"):
            data.append(line.removeprefix("data:").removeprefix(" "))
    if data:
        raise ValueError("Unterminated SSE event")


@dataclass
class _ToolDelta:
    call_id: str = ""
    name: str = ""
    arguments: list[str] = field(default_factory=list)

    def update(self, delta: dict) -> None:
        if call_id := delta.get("id"):
            if self.call_id and self.call_id != call_id:
                raise ValueError("Tool call ID changed during streaming")
            self.call_id = call_id
        function = delta.get("function") or {}
        if name := function.get("name"):
            self.name += name
        if arguments := function.get("arguments"):
            self.arguments.append(arguments)

    def complete(self) -> ToolCall:
        arguments = json.loads("".join(self.arguments))
        if not self.call_id or not self.name or not isinstance(arguments, dict):
            raise ValueError("Incomplete tool call")
        return ToolCall(id=self.call_id, name=self.name, arguments=arguments)


@dataclass
class _CompletionState:
    """Validated Chat Completions wire data, populated after full consumption."""

    content: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)
    stop_reason: str | None = None


def _completion_deltas(
    events: Iterator[str], state: _CompletionState, *, provider: str, tools: bool,
) -> Iterator[tuple[dict, dict | None]]:
    """Parse the common wire envelope without interpreting provider fields.

    A None delta exposes each chunk for provider-specific usage extraction;
    subsequent deltas are validated choices. State is committed only once the
    stream has a valid terminal marker and complete tool arguments.
    """
    content: list[str] = []
    calls: dict[int, _ToolDelta] = {}
    finish = None
    ended = False
    for event in events:
        if event == "[DONE]":
            ended = True
            break
        chunk = json.loads(event)
        if chunk.get("error") is not None:
            if is_context_length_error(400, chunk):
                raise ContextLengthExceeded(f"{provider} rejected the request because its context is too long.")
            raise RuntimeError(f"{provider} reported an error during streaming.")
        yield chunk, None
        choices = chunk.get("choices") or []
        if not choices:
            continue
        choice = choices[0]
        delta = choice.get("delta") or {}
        if finish is not None:
            # A terminal choice may be repeated alongside final usage.
            meaningful = any(value for key, value in delta.items() if key != "role")
            if meaningful or choice.get("finish_reason") not in (None, finish):
                raise ValueError("Unexpected choice after completion")
            continue
        finish = choice.get("finish_reason") or finish
        if delta.get("refusal"):
            raise RuntimeError(f"{provider} refused the request.")
        yield chunk, delta
        if text := delta.get("content"):
            content.append(text)
        for call in delta.get("tool_calls") or []:
            index = call["index"]
            if not tools or _count(index) is None:
                raise ValueError("Unexpected tool call")
            calls.setdefault(index, _ToolDelta()).update(call)
    if not ended or not finish:
        raise RuntimeError(f"{provider} stream ended before completion.")
    if finish not in {"stop", "length", "tool_calls"} or bool(calls) != (finish == "tool_calls"):
        raise RuntimeError(f"{provider} did not return a complete answer or tool batch.")
    proposed = [calls[index].complete() for index in sorted(calls)]
    if len({call.id for call in proposed}) != len(proposed):
        raise ValueError("Duplicate tool call ID")
    state.content = "".join(content)
    state.tool_calls = proposed
    state.stop_reason = "length" if finish == "length" else None
