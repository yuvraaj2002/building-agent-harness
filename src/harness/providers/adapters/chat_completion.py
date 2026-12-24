"""Shared implementation for providers using the Chat Completions API."""

import json
import os
from abc import ABC, abstractmethod
from collections.abc import Iterator
from math import ceil
from typing import Any

import httpx

from harness.enums import RoleEnum
from harness.prompts import SYSTEM_PROMPT
from harness.providers.adapters.streaming import (
    _CompletionState,
    _completion_deltas,
    _count,
    _sse_data,
)
from harness.providers.errors import ContextLengthExceeded, is_context_length_error
from harness.providers.model_adapter import TokenSink
from harness.providers.model_metadata import ModelMetadata, PromptEstimate, resolve_model_metadata
from harness.tools import ToolRegistry
from harness.types import Message, ToolCall, TokenUsage
from harness.types.message import ProviderContinuation


class ChatCompletionAdapter(ABC):
    """Serialize history, send requests, and assemble a harness Message.

    Subclasses customize request options, usage fields, reasoning display, and
    continuation replay. This base class implements a shared wire format;
    ModelAdapter remains the public contract consumed by the runtime.
    """

    @property
    def metadata(self) -> ModelMetadata:
        return self.model_metadata()

    def model_metadata(self, model: str | None = None) -> ModelMetadata:
        return self._metadata_override or resolve_model_metadata(self.provider, model or self.model, self.base_url)

    def _context_window(self, model: str) -> int:
        return self.model_metadata(model).context_window

    provider: str
    base_url: str
    api_key_env: str

    def _requires_api_key(self) -> bool:
        return True

    def _request_headers(self) -> dict[str, str]:
        headers = {"Accept": "text/event-stream"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        return headers

    def __init__(
        self, *, model: str, registry: ToolRegistry | None = None, api_key: str | None = None,
        client: httpx.Client | None = None, think: bool = True, base_url: str | None = None,
        metadata: ModelMetadata | None = None,
    ) -> None:
        self.model = self._model_id(model)
        self._metadata_override = metadata
        self.registry = registry if registry is not None else ToolRegistry()
        self.api_key = os.getenv(self.api_key_env) if api_key is None else api_key
        if base_url is not None:
            self.base_url = base_url
        self.think = think
        self._owns_client = client is None
        self._client = client or httpx.Client(timeout=120, trust_env=False)

    def close(self) -> None:
        if self._owns_client:
            self._client.close()

    @staticmethod
    def _model_id(value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Model ID must not be blank.")
        return value

    def _replay(self, message: Message, model: str) -> dict[str, Any]:
        continuation = message.provider_continuation
        if continuation is not None and continuation.provider == self.provider and continuation.model == model:
            return continuation.data
        return {}

    def _messages(self, messages: list[Message], model: str, *, tools: bool) -> list[dict]:
        wire: list[dict] = [{"role": "system", "content": SYSTEM_PROMPT}]
        pending: list[ToolCall] = []
        for message in messages:
            if message.role == RoleEnum.TOOL:
                if not pending or pending[0].name != message.name:
                    raise ValueError("Tool result has no matching proposal in model history.")
                wire.append({"role": "tool", "content": message.content, "tool_call_id": pending.pop(0).id})
                continue
            if pending:
                raise ValueError("Model history has tool proposals without results.")
            entry: dict[str, Any] = {"role": message.role.value, "content": message.content}
            if message.role == RoleEnum.ASSISTANT:
                pending = list(message.tool_calls)
                if pending:
                    entry["tool_calls"] = [
                        {"id": call.id, "type": "function",
                         "function": {"name": call.name, "arguments": json.dumps(call.arguments)}}
                        for call in pending
                    ]
                entry.update(self._replay(message, model))
            wire.append(entry)
        if pending:
            raise ValueError("Model history has tool proposals without results.")
        return wire

    def _base_request(self, messages: list[Message], model: str, *, tools: bool = True) -> dict:
        if not messages:
            raise ValueError("Generation requires at least one message.")
        tool_definitions = [
            {"type": "function", "function": {
                "name": spec.name, "description": spec.description, "parameters": spec.parameters,
            }}
            for spec in self.registry.specs() if tools
        ]
        wire = self._messages(messages, model, tools=bool(tool_definitions))
        body = {
            "model": model, "messages": wire, "stream": True,
            "stream_options": {"include_usage": True}, "max_tokens": self.model_metadata(model).max_output_tokens,
            **self._options(),
        }
        if tool_definitions:
            body["tools"] = tool_definitions
        return body

    def estimate_prompt(
        self, messages: list[Message], *, model: str | None = None, tools: bool = True,
    ) -> PromptEstimate:
        model_id = self.model if model is None else self._model_id(model)
        body = self._request(messages, model_id, tools=tools)
        # Approximation over the serialized request, including tool schemas and replay.
        size = len(json.dumps(body, ensure_ascii=False, separators=(",", ":")))
        output_limit = body["max_completion_tokens"] if "max_completion_tokens" in body else body["max_tokens"]
        return PromptEstimate(model_id, ceil(size / 3.5), self._context_window(model_id), output_limit)

    def generate(
        self, messages: list[Message], *, on_token: TokenSink | None = None, model: str | None = None,
        tools: bool = True,
    ) -> Message:
        return self._generate(messages, self.model if model is None else self._model_id(model), on_token, tools=tools)

    def _generate(
        self, messages: list[Message], model: str, on_token: TokenSink | None, *, tools: bool = True,
    ) -> Message:
        if self._requires_api_key() and not self.api_key:
            raise RuntimeError(
                f"Save a key for {self.provider} in Settings → Providers or export {self.api_key_env}."
            )
        body = self._request(messages, model, tools=tools)
        try:
            with self._client.stream(
                "POST", f"{self.base_url}/chat/completions", json=body,
                headers=self._request_headers(),
                follow_redirects=False,
            ) as response:
                if response.is_error:
                    # Error bodies must be read while the streaming response is open.
                    response.read()
                    try:
                        payload = response.json()
                    except ValueError:
                        payload = {"error": response.text}
                    if is_context_length_error(response.status_code, payload):
                        raise ContextLengthExceeded(f"{self.provider} rejected the request because its context is too long.")
                response.raise_for_status()
                return self._assemble(
                    _sse_data(response.iter_lines()), model, on_token,
                    tools="tools" in body,
                )
        except httpx.HTTPStatusError as exc:
            raise RuntimeError(f"{self.provider} rejected the request (HTTP {exc.response.status_code}).") from None
        except httpx.RequestError:
            raise RuntimeError(f"{self.provider} connection failed during generation.") from None
        except (ValueError, TypeError, AttributeError, KeyError):
            raise RuntimeError(f"{self.provider} returned an invalid completion stream.") from None

    def _assemble(
        self, events: Iterator[str], model: str, on_token: TokenSink | None, *, tools: bool,
    ) -> Message:
        state = _CompletionState()
        deltas: list[dict] = []
        usage = None
        for chunk, delta in _completion_deltas(
            events, state, provider=self.provider, tools=tools,
        ):
            if delta is None:
                if reported := self._reported_usage(chunk):
                    usage = TokenUsage(input_tokens=_count(reported.get("prompt_tokens")),
                                       output_tokens=_count(reported.get("completion_tokens")))
                continue
            self._interpret_delta(delta, on_token)
            if on_token is not None and (text := delta.get("content")):
                on_token("content", text)
            deltas.append(delta)
        replay = self._continuation(deltas, tools=tools)
        return Message(
            role=RoleEnum.ASSISTANT, content=state.content, provider=self.provider, model=model,
            tool_calls=state.tool_calls, usage=usage, stop_reason=state.stop_reason,
            provider_continuation=ProviderContinuation(provider=self.provider, model=model, data=replay) if replay else None,
        )

    def _request(self, messages: list[Message], model: str, *, tools: bool = True) -> dict:
        return self._base_request(messages, model, tools=tools)

    def _options(self) -> dict:
        return {}

    def _reported_usage(self, chunk: dict) -> dict | None:
        return chunk.get("usage")

    @abstractmethod
    def _continuation(self, deltas: list[dict], *, tools: bool) -> dict:
        """Return provider-specific state needed to replay this response."""
        raise NotImplementedError

    @abstractmethod
    def _interpret_delta(self, delta: dict, on_token: TokenSink | None) -> None:
        """Interpret provider-specific reasoning fields."""
        raise NotImplementedError

    @staticmethod
    def _emit_reasoning(delta: dict, on_token: TokenSink | None) -> None:
        details = delta.get("reasoning_details") or []
        if on_token is not None:
            thinking = delta.get("reasoning_content") or delta.get("reasoning")
            if isinstance(thinking, str) and thinking:
                on_token("thinking", thinking)
            else:
                for part in details:
                    field = {"reasoning.text": "text", "reasoning.summary": "summary"}.get(part.get("type"))
                    visible = part.get(field) if field else None
                    if isinstance(visible, str) and visible:
                        on_token("thinking", visible)
