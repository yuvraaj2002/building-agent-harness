"""OpenRouter Chat Completions adapter."""

from typing import Any

import httpx
from pydantic import BaseModel

from harness.providers.adapters.adapter_support import _AdapterSupport
from harness.providers.model_adapter import ModelAdapter, TokenSink
from harness.types import Message


class OpenRouterAdapter(_AdapterSupport, ModelAdapter):
    provider = "openrouter"
    base_url = "https://openrouter.ai/api/v1"
    api_key_env = "OPENROUTER_API_KEY"

    _models: dict[str, int | None] | None = None

    def _context_window(self, model: str) -> int | None:
        if not self.api_key:
            return None
        if self._models is None:
            try:
                response = self._client.get(f"{self.base_url}/models", timeout=5, follow_redirects=False)
                response.raise_for_status()
                self._models = {
                    entry["id"]: entry.get("context_length") for entry in response.json()["data"]
                }
            except (httpx.HTTPError, ValueError, KeyError, TypeError, AttributeError):
                self._models = {}
        window = self._models.get(model)
        return window if type(window) is int and window > 0 else None

    def _options(self, schema: type[BaseModel] | None) -> dict[str, Any]:
        options = {
            "reasoning": {"enabled": self.think},
            "provider": {"require_parameters": True, "allow_fallbacks": False},
        }
        if schema is not None:
            options["response_format"] = {
                "type": "json_schema",
                "json_schema": {"name": schema.__name__, "schema": schema.model_json_schema()},
            }
        return options

    def _continuation(self, deltas: list[dict], *, tools: bool) -> dict[str, Any]:
        details: list[dict] = []
        by_index: dict[int, dict] = {}
        for delta in deltas:
            for part in delta.get("reasoning_details") or []:
                index = part.get("index")
                if index is None:
                    details.append(dict(part))
                    continue
                if index not in by_index:
                    by_index[index] = dict(part)
                    details.append(by_index[index])
                    continue
                target = by_index[index]
                for key, value in part.items():
                    if key in {"text", "summary", "data"} and isinstance(value, str):
                        target[key] = (target.get(key) or "") + value
                    elif value is not None:
                        target[key] = value
        return {"reasoning_details": details} if details else {}

    def _request(self, messages: list[Message], model: str, schema: type[BaseModel] | None) -> dict:
        return self._base_request(messages, model, schema)

    def _reported_usage(self, chunk: dict) -> dict | None:
        return chunk.get("usage")

    def _interpret_delta(self, delta: dict, on_token: TokenSink | None) -> None:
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
