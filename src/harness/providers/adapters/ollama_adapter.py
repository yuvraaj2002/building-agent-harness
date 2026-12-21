"""Local or hosted Ollama Chat Completions adapter."""

from ipaddress import ip_address

import httpx

from harness.providers.adapters.chat_completion import ChatCompletionAdapter
from harness.providers.model_adapter import TokenSink


class OllamaAdapter(ChatCompletionAdapter):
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

    def _continuation(self, deltas: list[dict], *, tools: bool) -> dict:
        return {}

    def _interpret_delta(self, delta: dict, on_token: TokenSink | None) -> None:
        self._emit_reasoning(delta, on_token)
