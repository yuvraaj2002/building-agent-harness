from __future__ import annotations

from typing import Any

import httpx

from harness.enums import RoleEnum
from harness.prompts import SYSTEM_PROMPT
from harness.tools import ToolRegistry
from harness.types import Message, ToolCall, ToolSpec

DEFAULT_HOST = "http://localhost:11434"
DEFAULT_MODEL = "qwen3:4b"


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


def messages_to_ollama(messages: list[Message]) -> list[dict[str, object]]:
    """Map harness Messages to Ollama chat messages (system prompt prepended)."""
    payload: list[dict[str, object]] = [
        {"role": "system", "content": SYSTEM_PROMPT},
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


def response_to_message(data: dict[str, Any]) -> Message:
    """Parse an Ollama /api/chat JSON body into a harness assistant Message."""
    raw = data.get("message") or {}
    if not isinstance(raw, dict):
        raise ValueError("ollama response missing message object")

    content = raw.get("content") or ""
    if not isinstance(content, str):
        content = str(content)

    tool_calls: list[ToolCall] = []
    for index, item in enumerate(raw.get("tool_calls") or []):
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

    return Message(
        role=RoleEnum.ASSISTANT,
        content=content,
        tool_calls=tool_calls,
    )


class OllamaModel:
    """Real LLM via Ollama /api/chat with tool schemas from the registry."""

    def __init__(
        self,
        registry: ToolRegistry,
        *,
        model: str = DEFAULT_MODEL,
        host: str = DEFAULT_HOST,
        timeout: float = 120.0,
        client: httpx.Client | None = None,
    ) -> None:
        self.registry = registry
        self.model = model
        self.host = host.rstrip("/")
        self._owns_client = client is None
        self._client = client or httpx.Client(timeout=timeout)

    def close(self) -> None:
        if self._owns_client:
            self._client.close()

    def generate(self, messages: list[Message]) -> Message:
        if not messages:
            raise ValueError("OllamaModel.generate requires at least one message")

        body = {
            "model": self.model,
            "messages": messages_to_ollama(messages),
            "tools": tool_specs_to_ollama(self.registry.specs()),
            "stream": False,
            "think": False,
        }
        try:
            response = self._client.post(f"{self.host}/api/chat", json=body)
            response.raise_for_status()
        except httpx.HTTPError as exc:
            raise RuntimeError(f"ollama request failed: {exc}") from exc

        try:
            data = response.json()
        except ValueError as exc:
            raise RuntimeError("ollama returned non-JSON response") from exc

        if not isinstance(data, dict):
            raise RuntimeError("ollama returned unexpected JSON payload")

        return response_to_message(data)
