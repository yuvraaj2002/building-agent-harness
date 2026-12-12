from __future__ import annotations

import json
from collections.abc import Callable, Generator
from contextlib import closing
from typing import Any, TypeVar, overload

import httpx
from pydantic import BaseModel

from harness.enums import RoleEnum
from harness.memory import context_config
from harness.memory.context_management import ContextCountingUnavailable, ContextWindow
from harness.prompts import SYSTEM_PROMPT
from harness.providers.model import TokenSink
from harness.tools import ToolRegistry
from harness.types import Message, TokenUsage, ToolCall, ToolSpec
from harness.types.context import ContextSnapshot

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
    """Map harness messages to the Ollama chat format."""
    # LFM2.5's template reads assistant content and ignores tool_calls.
    content_tool_calls = (model or "").rsplit("/", 1)[-1].lower().startswith("lfm2.5")
    payload: list[dict[str, object]] = [{"role": "system", "content": system_prompt}]

    for message in messages:
        entry: dict[str, object] = {"role": message.role.value, "content": message.content}
        if message.role == RoleEnum.TOOL:
            entry["tool_name"] = message.name or "unknown"
        elif message.role == RoleEnum.ASSISTANT and message.tool_calls:
            entry["tool_calls"] = [
                {
                    "type": "function",
                    "function": {"name": call.name, "arguments": call.arguments},
                }
                for call in message.tool_calls
            ]
            if content_tool_calls:
                calls = []
                for call in message.tool_calls:
                    arguments = ", ".join(f"{key}={value!r}" for key, value in call.arguments.items())
                    calls.append(f"{call.name}({arguments})")
                entry["content"] = (
                    f"<|tool_call_start|>[{', '.join(calls)}]<|tool_call_end|>{message.content}"
                )
        payload.append(entry)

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


def strip_leaked_thinking(content: str) -> str:
    """Keep visible content after the last closing thinking tag."""
    marker = "</think>"
    end = content.lower().rfind(marker)
    if end >= 0:
        content = content[end + len(marker):]
    return content.strip()


class OllamaModel:
    """Shared Ollama inference for agent turns and schema-constrained requests."""

    def __init__(
        self,
        registry: ToolRegistry | None = None,
        *,
        model: str = DEFAULT_MODEL,
        host: str = DEFAULT_HOST,
        timeout: float = 300.0,
        client: httpx.Client | None = None,
        think: bool = True,
        skill_catalog: str = "",
    ) -> None:
        self.registry = registry if registry is not None else ToolRegistry()
        self.model = model
        self.host = host.rstrip("/")
        self.think = think
        self.skill_catalog = skill_catalog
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
        if self.skill_catalog and response_schema is None and system_prompt == SYSTEM_PROMPT:
            system_prompt += (
                "\n\nAvailable skills:\n" + self.skill_catalog
                + "\nUse load_skill for relevant skills whose instructions are not already loaded."
            )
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
        final_chunk: dict[str, Any] = {}

        with closing(self._chat_stream(body)) as chunks:
            for chunk in chunks:
                raw = chunk.get("message")
                if isinstance(raw, dict):
                    for kind in ("thinking", "content"):
                        delta = raw.get(kind)
                        if isinstance(delta, str) and delta:
                            if kind == "content":
                                content_parts.append(delta)
                            if on_token is not None:
                                on_token(kind, delta)
                    # Later chunks can refine the tool calls.
                    tool_calls = _parse_tool_calls(raw.get("tool_calls")) or tool_calls
                if chunk.get("done"):
                    final_chunk = chunk
                    break

        content = "".join(content_parts)
        if response_schema is not None:
            if not final_chunk:
                raise RuntimeError("ollama stream ended before the structured response completed")
            if final_chunk.get("done_reason") == "length":
                raise RuntimeError("ollama structured response exceeded the output limit")
            return response_schema.model_validate_json(content)

        return Message(
            role=RoleEnum.ASSISTANT,
            content=strip_leaked_thinking(content),
            tool_calls=tool_calls,
            usage=usage_from_response(final_chunk),
        )

    def _chat_stream(self, body: dict[str, Any]) -> Generator[dict[str, Any]]:
        try:
            with self._client.stream("POST", f"{self.host}/api/chat", json=body) as response:
                response.raise_for_status()
                for line in response.iter_lines():
                    if not line:
                        continue
                    try:
                        chunk = json.loads(line)
                    except json.JSONDecodeError as exc:
                        raise RuntimeError("ollama returned non-JSON stream chunk") from exc
                    if isinstance(chunk, dict):
                        if chunk.get("error"):
                            raise RuntimeError(f"ollama request failed: {chunk['error']}")
                        yield chunk
        except httpx.HTTPError as exc:
            raise RuntimeError(f"ollama request failed: {exc}") from exc
