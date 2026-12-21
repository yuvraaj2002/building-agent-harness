"""Direct DeepSeek Chat Completions adapter."""

from typing import Any

from harness.enums import RoleEnum
from harness.providers.adapters.chat_completion import ChatCompletionAdapter
from harness.providers.model_adapter import TokenSink
from harness.types import Message


class DeepSeekAdapter(ChatCompletionAdapter):
    provider = "deepseek"
    base_url = "https://api.deepseek.com"
    api_key_env = "DEEPSEEK_API_KEY"

    def _options(self) -> dict[str, Any]:
        return {"thinking": {"type": "enabled" if self.think else "disabled"}}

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

    def _continuation(self, deltas: list[dict], *, tools: bool) -> dict[str, Any]:
        if not self.think:
            return {}
        reasoning = "".join(delta.get("reasoning_content") or "" for delta in deltas)
        return {"reasoning_content": reasoning} if tools or reasoning else {}

    def _interpret_delta(self, delta: dict, on_token: TokenSink | None) -> None:
        self._emit_reasoning(delta, on_token)
