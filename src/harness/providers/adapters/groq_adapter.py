"""Groq Chat Completions adapter."""

from harness.providers.adapters.adapter_support import _AdapterSupport
from harness.providers.model_adapter import ModelAdapter, TokenSink
from harness.types import Message

_GPT_OSS_MODELS = {"openai/gpt-oss-20b", "openai/gpt-oss-120b"}


class GroqAdapter(_AdapterSupport, ModelAdapter):
    provider = "groq"
    base_url = "https://api.groq.com/openai/v1"
    api_key_env = "GROQ_API_KEY"

    def _context_window(self, model: str) -> int | None:
        return 131_072 if model in _GPT_OSS_MODELS else None

    def _request(self, messages: list[Message], model: str) -> dict:
        body = self._base_request(messages, model)
        body["max_completion_tokens"] = body.pop("max_tokens")
        if model in _GPT_OSS_MODELS:
            body["include_reasoning"] = self.think
        return body

    def _options(self) -> dict:
        return {}

    def _reported_usage(self, chunk: dict) -> dict | None:
        return chunk.get("usage") or (chunk.get("x_groq") or {}).get("usage")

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
