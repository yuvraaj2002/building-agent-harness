from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any, TypeVar, overload

import httpx
from pydantic import BaseModel

from harness.enums import RoleEnum
from harness.memory import context_config
from harness.memory.context_management import ContextCountingUnavailable, ContextWindow
from harness.types.context import ContextSnapshot
from harness.prompts import SYSTEM_PROMPT
from harness.providers.model import TokenSink
from harness.tools import ToolRegistry
from harness.types import Message, TokenUsage, ToolCall, ToolSpec

DEFAULT_HOST = "http://localhost:11434"
DEFAULT_MODEL = "LiquidAI/lfm2.5-1.2b-instruct:latest"
StructuredResponse = TypeVar("StructuredResponse", bound=BaseModel)


def tool_specs_to_ollama(specs: list[ToolSpec]) -> list[dict[str, object]]:
    """Convert harness ToolSpecs into Ollama /api/chat tools payloads."""
    return [
        {
            "type": "function",
            "function": {
                "name": spec.name,
                "description": spec.description,
                "parameters": spec.parameters,
            },
        }
        for spec in specs
    ]


def messages_to_ollama(
    messages: list[Message], *, model: str | None = None, system_prompt: str = SYSTEM_PROMPT,
) -> list[dict[str, object]]:
    """Map messages, preserving calls for content-only LFM2.5 templates.

    The installed LiquidAI chat template renders assistant content but ignores
    its structured tool_calls field. Mirror calls in LFM2.5's native format so
    subsequent turns can see which actions already produced the observations.
    Other models retain their normal structured-message representation.
    """
    content_tool_calls = bool(model and model.split("/")[-1].lower().startswith("lfm2.5"))
    payload: list[dict[str, object]] = [
        {"role": "system", "content": system_prompt},
    ]

    for message in messages:
        if message.role == RoleEnum.SYSTEM:
            payload.append({"role": "system", "content": message.content})
        elif message.role == RoleEnum.USER:
            payload.append({"role": "user", "content": message.content})
        elif message.role == RoleEnum.ASSISTANT:
            entry: dict[str, object] = {
                "role": "assistant",
                "content": message.content,
            }
            if message.tool_calls:
                if content_tool_calls:
                    calls = ", ".join(
                        f"{call.name}(" + ", ".join(
                            f"{key}={value!r}" for key, value in call.arguments.items()
                        ) + ")"
                        for call in message.tool_calls
                    )
                    entry["content"] = (
                        f"<|tool_call_start|>[{calls}]<|tool_call_end|>"
                        + message.content
                    )
                entry["tool_calls"] = [
                    {
                        "type": "function",
                        "function": {
                            "name": call.name,
                            "arguments": call.arguments,
                        },
                    }
                    for call in message.tool_calls
                ]
            payload.append(entry)
        elif message.role == RoleEnum.TOOL:
            tool_name = message.name or "unknown"
            payload.append(
                {
                    "role": "tool",
                    "tool_name": tool_name,
                    "content": message.content,
                }
            )

    return payload


def _parse_tool_calls(raw_calls: object) -> list[ToolCall]:
    tool_calls: list[ToolCall] = []
    if not isinstance(raw_calls, list):
        return tool_calls
    for index, item in enumerate(raw_calls):
        if not isinstance(item, dict):
            continue
        function = item.get("function") or {}
        if not isinstance(function, dict):
            continue
        name = function.get("name")
        if not isinstance(name, str) or not name:
            continue
        arguments = function.get("arguments") or {}
        if not isinstance(arguments, dict):
            arguments = {}
        call_id = item.get("id")
        if not isinstance(call_id, str) or not call_id:
            call_id = f"call_{index}"
        tool_calls.append(
            ToolCall(id=call_id, name=name, arguments=dict(arguments))
        )
    return tool_calls


def usage_from_response(data: dict[str, Any]) -> TokenUsage | None:
    def count(key: str) -> int | None:
        value = data.get(key)
        return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else None

    input_tokens = count("prompt_eval_count")
    output_tokens = count("eval_count")
    if input_tokens is None and output_tokens is None:
        return None
    return TokenUsage(input_tokens=input_tokens, output_tokens=output_tokens)


def response_to_message(data: dict[str, Any]) -> Message:
    """Parse an Ollama /api/chat JSON body into a harness assistant Message."""
    raw = data.get("message") or {}
    if not isinstance(raw, dict):
        raise ValueError("ollama response missing message object")

    content = raw.get("content") or ""
    if not isinstance(content, str):
        content = str(content)

    return Message(
        role=RoleEnum.ASSISTANT,
        content=content,
        tool_calls=_parse_tool_calls(raw.get("tool_calls")),
        usage=usage_from_response(data),
    )


def strip_leaked_thinking(content: str) -> str:
    """Remove hidden reasoning tags that leaked into visible content."""
    lower = content.lower()
    marker = "</think>"
    idx = lower.rfind(marker)
    if idx >= 0:
        return content[idx + len(marker) :].strip()
    # Fallback: strip a full <think>...</think> block if present.
    start = lower.find("<think>")
    end = lower.find("</think>")
    if start >= 0 and end > start:
        return (content[:start] + content[end + len("</think>") :]).strip()
    return content.strip()


class OllamaModel:
    """Shared Ollama inference for agent turns and schema-constrained requests."""

    def __init__(
        self,
        registry: ToolRegistry,
        *,
        model: str = DEFAULT_MODEL,
        host: str = DEFAULT_HOST,
        timeout: float = 300.0,
        client: httpx.Client | None = None,
        think: bool = True,
    ) -> None:
        self.registry = registry
        self.model = model
        self.host = host.rstrip("/")
        self.think = think
        self._owns_client = client is None
        self._client = client or httpx.Client(timeout=timeout)

    def close(self) -> None:
        if self._owns_client:
            self._client.close()

    def request_body(
        self,
        messages: list[Message],
        *,
        model: str | None = None,
        system_prompt: str = SYSTEM_PROMPT,
        response_schema: type[BaseModel] | None = None,
        think: bool | None = None,
        options: dict[str, int | float] | None = None,
    ) -> dict[str, Any]:
        model_id = self.model if model is None else model
        if think is None:
            think = self.think if response_schema is None else False
        body = {
            "model": model_id,
            "messages": messages_to_ollama(messages, model=model_id, system_prompt=system_prompt),
            "stream": True,
            "think": think,
            "truncate": False,
            "shift": False,
            "options": {
                "num_ctx": context_config.CONTEXT_WINDOW,
                "num_predict": context_config.MAX_OUTPUT_TOKENS,
                **(options or {}),
            },
        }
        if response_schema is None:
            body["tools"] = tool_specs_to_ollama(self.registry.specs())
        else:
            body["format"] = response_schema.model_json_schema()
        return body

    def render_prompt(self, body: dict[str, Any]) -> str:
        """Ask Ollama to render a prepared chat request without generating."""
        response = self._client.post(f"{self.host}/api/chat", json={
            **body, "stream": False, "_debug_render_only": True,
        })
        response.raise_for_status()
        rendered = response.json().get("_debug_info", {}).get("rendered_template")
        if not isinstance(rendered, str):
            raise ContextCountingUnavailable("Ollama did not return a rendered prompt; preflight is unavailable.")
        return rendered

    def preflight(
        self,
        messages: list[Message],
        on_context: Callable[[ContextSnapshot], None] | None = None,
    ) -> bool:
        """Render without inference and check the prompt against the active allocation."""
        rendered = self.render_prompt(self.request_body(messages))
        running = self._client.get(f"{self.host}/api/ps")
        running.raise_for_status()
        for loaded in running.json().get("models", []):
            name = loaded.get("name") or loaded.get("model") or ""
            if name.removesuffix(":latest").casefold() == self.model.removesuffix(":latest").casefold():
                window = loaded.get("context_length")
                if not isinstance(window, int) or isinstance(window, bool) or window <= 0:
                    break
                return ContextWindow.should_compact(
                    model=self.model, digest=loaded.get("digest", ""), rendered=rendered,
                    context_window=window, on_context=on_context,
                )
        raise ContextCountingUnavailable("Cannot verify Ollama's active context allocation; generation paused.")

    @overload
    def generate(
        self,
        messages: list[Message],
        *,
        on_token: TokenSink | None = None,
        model: str | None = None,
        system_prompt: str = SYSTEM_PROMPT,
        response_schema: None = None,
        think: bool | None = None,
        options: dict[str, int | float] | None = None,
    ) -> Message: ...

    @overload
    def generate(
        self,
        messages: list[Message],
        *,
        on_token: TokenSink | None = None,
        model: str | None = None,
        system_prompt: str = SYSTEM_PROMPT,
        response_schema: type[StructuredResponse],
        think: bool | None = None,
        options: dict[str, int | float] | None = None,
    ) -> StructuredResponse: ...

    def generate(
        self,
        messages: list[Message],
        *,
        on_token: TokenSink | None = None,
        model: str | None = None,
        system_prompt: str = SYSTEM_PROMPT,
        response_schema: type[BaseModel] | None = None,
        think: bool | None = None,
        options: dict[str, int | float] | None = None,
    ) -> Message | BaseModel:
        """Generate an assistant message or validate the completed JSON against a schema."""
        if not messages:
            raise ValueError("OllamaModel.generate requires at least one message")

        body = self.request_body(
            messages, model=model, system_prompt=system_prompt, response_schema=response_schema,
            think=think, options=options,
        )

        content_parts: list[str] = []
        tool_calls: list[ToolCall] = []
        usage: TokenUsage | None = None

        try:
            with self._client.stream(
                "POST",
                f"{self.host}/api/chat",
                json=body,
            ) as response:
                response.raise_for_status()
                for line in response.iter_lines():
                    if not line:
                        continue
                    try:
                        data = json.loads(line)
                    except json.JSONDecodeError as exc:
                        raise RuntimeError(
                            "ollama returned non-JSON stream chunk"
                        ) from exc
                    if not isinstance(data, dict):
                        continue
                    if data.get("error"):
                        raise RuntimeError(f"ollama request failed: {data['error']}")

                    raw = data.get("message") or {}
                    if not isinstance(raw, dict):
                        raw = {}

                    thinking = raw.get("thinking") or ""
                    if isinstance(thinking, str) and thinking:
                        if on_token is not None:
                            on_token("thinking", thinking)

                    content = raw.get("content") or ""
                    if isinstance(content, str) and content:
                        content_parts.append(content)
                        if on_token is not None:
                            on_token("content", content)

                    parsed_calls = _parse_tool_calls(raw.get("tool_calls"))
                    if parsed_calls:
                        # Later chunks may refine tool_calls; keep the latest non-empty set.
                        tool_calls = parsed_calls

                    if data.get("done"):
                        if response_schema is not None:
                            if data.get("done_reason") == "length":
                                raise RuntimeError("ollama structured response exceeded the output limit")
                            return response_schema.model_validate_json("".join(content_parts))
                        usage = usage_from_response(data)
                        break
        except httpx.HTTPError as exc:
            raise RuntimeError(f"ollama request failed: {exc}") from exc

        if response_schema is not None:
            raise RuntimeError("ollama stream ended before the structured response completed")
        content = strip_leaked_thinking("".join(content_parts))
        return Message(
            role=RoleEnum.ASSISTANT,
            content=content,
            tool_calls=tool_calls,
            usage=usage,
        )
