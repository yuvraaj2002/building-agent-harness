"""Local or hosted Ollama Chat Completions adapter."""

from ipaddress import ip_address
from typing import Any

import httpx
from pydantic import BaseModel

from harness.providers.adapters.chat_completion_transport import _ChatCompletionTransport


class OllamaAdapter(_ChatCompletionTransport):
    provider = "ollama"
    base_url = "http://localhost:11434/v1"
    api_key_env = "OLLAMA_API_KEY"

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
