"""Groq Chat Completions adapter."""

import json

from pydantic import BaseModel

from harness.providers.adapters.chat_completion_transport import _ChatCompletionTransport
from harness.types import Message

_GPT_OSS_MODELS = {"openai/gpt-oss-20b", "openai/gpt-oss-120b"}


class GroqAdapter(_ChatCompletionTransport):
    provider = "groq"
    base_url = "https://api.groq.com/openai/v1"
    api_key_env = "GROQ_API_KEY"

    def _context_window(self, model: str) -> int | None:
        return 131_072 if model in _GPT_OSS_MODELS else None

    def _request(self, messages: list[Message], model: str, schema: type[BaseModel] | None) -> dict:
        body = super()._request(messages, model, schema)
        body["max_completion_tokens"] = body.pop("max_tokens")
        if model in _GPT_OSS_MODELS:
            body["include_reasoning"] = self.think and schema is None
        if schema is not None:
            schema_json = json.dumps(schema.model_json_schema(), ensure_ascii=False)
            body["messages"][0]["content"] += f"\nReturn only a JSON object matching this schema:\n{schema_json}"
        return body

    def _options(self, schema: type[BaseModel] | None) -> dict:
        return {"response_format": {"type": "json_object"}} if schema is not None else {}

    def _reported_usage(self, chunk: dict) -> dict | None:
        return super()._reported_usage(chunk) or (chunk.get("x_groq") or {}).get("usage")
