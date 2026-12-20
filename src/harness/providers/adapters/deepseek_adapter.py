"""Direct DeepSeek Chat Completions adapter."""

import json
from typing import Any

from pydantic import BaseModel

from harness.enums import RoleEnum
from harness.providers.adapters.chat_completion_transport import _ChatCompletionTransport
from harness.types import Message


class DeepSeekAdapter(_ChatCompletionTransport):
    provider = "deepseek"
    base_url = "https://api.deepseek.com"
    api_key_env = "DEEPSEEK_API_KEY"

    def _context_window(self, model: str) -> int | None:
        return 1_000_000 if model in {"deepseek-flash", "deepseek-v4-pro"} else None

    def _options(self, schema: type[BaseModel] | None) -> dict[str, Any]:
        options = {"thinking": {"type": "enabled" if self.think else "disabled"}}
        if schema is not None:
            options["response_format"] = {"type": "json_object"}
        return options

    def _messages(self, messages: list[Message], model: str, *, tools: bool) -> list[dict]:
        wire = super()._messages(messages, model, tools=tools)
        if tools and self.think:
            for message in messages:
                if (message.role == RoleEnum.ASSISTANT and message.provider == self.provider
                        and message.model == model and not message.stop_reason
                        and "reasoning_content" not in self._replay(message, model)):
                    raise RuntimeError("DeepSeek reasoning needed for replay is missing. Start a new session.")
        if not tools or not self.think:
            for entry in wire:
                entry.pop("reasoning_content", None)
        return wire

    def _request(self, messages: list[Message], model: str, schema: type[BaseModel] | None) -> dict:
        body = super()._request(messages, model, schema)
        if schema is not None:
            schema_json = json.dumps(schema.model_json_schema(), ensure_ascii=False)
            body["messages"][0]["content"] += f"\nReturn a JSON object matching this schema:\n{schema_json}"
        return body

    def _continuation(self, deltas: list[dict], *, tools: bool) -> dict[str, Any]:
        if not self.think:
            return {}
        reasoning = "".join(delta.get("reasoning_content") or "" for delta in deltas)
        return {"reasoning_content": reasoning} if tools or reasoning else {}
