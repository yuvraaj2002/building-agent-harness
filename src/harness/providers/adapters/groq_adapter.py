"""Groq Chat Completions adapter."""

from harness.providers.adapters.chat_completion import ChatCompletionAdapter
from harness.providers.model_adapter import TokenSink
from harness.types import Message

_GPT_OSS_MODELS = {"openai/gpt-oss-20b", "openai/gpt-oss-120b"}


class GroqAdapter(ChatCompletionAdapter):
    provider = "groq"
    base_url = "https://api.groq.com/openai/v1"
    api_key_env = "GROQ_API_KEY"

    def _request(self, messages: list[Message], model: str, *, tools: bool = True) -> dict:
        body = self._base_request(messages, model, tools=tools)
        body["max_completion_tokens"] = body.pop("max_tokens")
        if model in _GPT_OSS_MODELS:
            body["include_reasoning"] = self.think
        return body

    def _reported_usage(self, chunk: dict) -> dict | None:
        return chunk.get("usage") or (chunk.get("x_groq") or {}).get("usage")

    def _continuation(self, deltas: list[dict], *, tools: bool) -> dict:
        return {}

    def _interpret_delta(self, delta: dict, on_token: TokenSink | None) -> None:
        self._emit_reasoning(delta, on_token)
