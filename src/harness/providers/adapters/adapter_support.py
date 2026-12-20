"""Private provider-neutral mechanics for Chat Completions adapters."""

import json
import os
from collections.abc import Callable, Iterator
from typing import Any, TypeVar

import httpx
from pydantic import BaseModel, ValidationError

from harness.enums import RoleEnum
from harness.memory.context_config import MAX_OUTPUT_TOKENS
from harness.prompts import SYSTEM_PROMPT
from harness.providers.adapter_types import ModelCapabilities, PromptEstimate, StructuredResult
from harness.providers.adapters.stream_primitives import (
    _CompletionState,
    _completion_deltas,
    _count,
    _sse_data,
)
from harness.providers.model_adapter import TokenSink
from harness.tools import ToolRegistry
from harness.types import Message, ToolCall, TokenUsage
from harness.types.context import ContextSnapshot
from harness.types.message import ProviderContinuation

Schema = TypeVar("Schema", bound=BaseModel)


class _AdapterSupport:
    """Private mechanics for adapters using the Chat Completions wire format.

    Only client ownership, history validation/serialization, estimation, and
    public-operation/error handling live here. Concrete adapters construct the
    request and interpret usage/reasoning/replay. The shared stream driver only
    delivers validated wire deltas and builds the public Message. This is not a
    public provider contract.
    """

    @property
    def capabilities(self) -> ModelCapabilities:
        """Describe optional features implemented by this adapter."""
        return ModelCapabilities(
            structured_output=True,
            prompt_estimation=self._context_window(self.model) is not None,
        )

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
    ) -> None:
        self.model = self._model_id(model)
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

    def _base_request(self, messages: list[Message], model: str, schema: type[BaseModel] | None) -> dict:
        if not messages:
            raise ValueError("Generation requires at least one message.")
        tools = [
            {"type": "function", "function": {
                "name": spec.name, "description": spec.description, "parameters": spec.parameters,
            }}
            for spec in self.registry.specs()
        ] if schema is None else []
        wire = self._messages(messages, model, tools=bool(tools))
        body = {
            "model": model, "messages": wire, "stream": True,
            "stream_options": {"include_usage": True}, "max_tokens": MAX_OUTPUT_TOKENS,
            **self._options(schema),
        }
        if tools:
            body["tools"] = tools
        return body

    def estimate_prompt(
        self, messages: list[Message], *, model: str | None = None,
        response_schema: type[BaseModel] | None = None,
    ) -> PromptEstimate:
        model_id = self.model if model is None else self._model_id(model)
        body = self._request(messages, model_id, response_schema)
        # Approximation over the serialized request, including tool schemas and replay.
        size = len(json.dumps(body, ensure_ascii=False, separators=(",", ":")).encode())
        output_limit = body["max_completion_tokens"] if "max_completion_tokens" in body else body["max_tokens"]
        return PromptEstimate(model_id, (size + 2) // 3, self._context_window(model_id), output_limit)

    def preflight(
        self, messages: list[Message], on_context: Callable[[ContextSnapshot], None] | None = None,
        *, model: str | None = None,
    ) -> bool:
        estimate = self.estimate_prompt(messages, model=model)
        window = estimate.context_window
        if window is None:
            return False
        exceeds = estimate.input_tokens + estimate.reserved_output > window
        if on_context is not None:
            on_context(ContextSnapshot(
                model=estimate.model, context_window=window, requested_context_window=window,
                input_tokens=estimate.input_tokens, reserved_output=estimate.reserved_output,
                threshold_tokens=window + 1, compaction_required=exceeds,
                reason="input_budget_exceeded" if exceeds else None, count_source="request_utf8_estimate",
            ))
        return exceeds

    def generate(
        self, messages: list[Message], *, on_token: TokenSink | None = None, model: str | None = None,
    ) -> Message:
        return self._generate(messages, self.model if model is None else self._model_id(model), on_token, None)

    def generate_structured(
        self, messages: list[Message], response_schema: type[Schema], *,
        on_token: TokenSink | None = None, model: str | None = None,
    ) -> StructuredResult[Schema]:
        response = self._generate(
            messages, self.model if model is None else self._model_id(model), on_token, response_schema,
        )
        try:
            value = response_schema.model_validate_json(response.content)
        except ValidationError:
            raise RuntimeError(f"{self.provider} output failed schema validation.") from None
        return StructuredResult(value=value, usage=response.usage)

    def _generate(
        self, messages: list[Message], model: str, on_token: TokenSink | None, schema: type[BaseModel] | None,
    ) -> Message:
        if self._requires_api_key() and not self.api_key:
            raise RuntimeError(
                f"Save a key for {self.provider} in Settings → Providers or export {self.api_key_env}."
            )
        body = self._request(messages, model, schema)
        try:
            with self._client.stream(
                "POST", f"{self.base_url}/chat/completions", json=body,
                headers=self._request_headers(),
                follow_redirects=False,
            ) as response:
                response.raise_for_status()
                return self._assemble(
                    _sse_data(response.iter_lines()), model, on_token,
                    tools="tools" in body, structured=schema is not None,
                )
        except httpx.HTTPStatusError as exc:
            raise RuntimeError(f"{self.provider} rejected the request (HTTP {exc.response.status_code}).") from None
        except httpx.RequestError:
            raise RuntimeError(f"{self.provider} connection failed during generation.") from None
        except (ValueError, TypeError, AttributeError, KeyError):
            raise RuntimeError(f"{self.provider} returned an invalid completion stream.") from None

    def _assemble(
        self, events: Iterator[str], model: str, on_token: TokenSink | None, *, tools: bool, structured: bool,
    ) -> Message:
        state = _CompletionState()
        deltas: list[dict] = []
        usage = None
        for chunk, delta in _completion_deltas(
            events, state, provider=self.provider, tools=tools, structured=structured,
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
