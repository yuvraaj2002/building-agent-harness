"""Local or hosted Ollama Chat Completions adapter."""

from ipaddress import ip_address
from typing import Any

import httpx
from pydantic import BaseModel

from harness.providers.adapters.adapter_support import _AdapterSupport
from harness.providers.model_adapter import ModelAdapter, TokenSink
from harness.types import Message


class OllamaAdapter(_AdapterSupport, ModelAdapter):
    provider = "ollama"
    base_url = "http://localhost:11434/v1"
    api_key_env = "OLLAMA_API_KEY"

    def _context_window(self, model: str) -> int | None:
        return None

    @staticmethod
    def _is_loopback(host: str | None) -> bool:
        if host == "localhost":
            return True
        try:
            return host is not None and ip_address(host).is_loopback
        except ValueError:
            return False

    def _requires_api_key(self) -> bool:
        return not self._is_loopback(httpx.URL(self.base_url).host)

    def _options(self, schema: type[BaseModel] | None) -> dict[str, Any]:
        if schema is None:
            return {}
        return {
            "response_format": {
                "type": "json_schema",
                "json_schema": {"name": schema.__name__, "schema": schema.model_json_schema()},
            },
        }

    def _request(self, messages: list[Message], model: str, schema: type[BaseModel] | None) -> dict:
        return self._base_request(messages, model, schema)

    def _reported_usage(self, chunk: dict) -> dict | None:
        return chunk.get("usage")

    def _continuation(self, deltas: list[dict], *, tools: bool) -> dict:
        return {}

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
