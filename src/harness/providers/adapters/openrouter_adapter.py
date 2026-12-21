"""OpenRouter Chat Completions adapter."""

from typing import Any

from harness.providers.adapters.chat_completion import ChatCompletionAdapter
from harness.providers.model_adapter import TokenSink


class OpenRouterAdapter(ChatCompletionAdapter):
    provider = "openrouter"
    base_url = "https://openrouter.ai/api/v1"
    api_key_env = "OPENROUTER_API_KEY"

    def _options(self) -> dict[str, Any]:
        return {
            "reasoning": {"enabled": self.think},
            "provider": {"require_parameters": True, "allow_fallbacks": False},
        }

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

    def _interpret_delta(self, delta: dict, on_token: TokenSink | None) -> None:
        self._emit_reasoning(delta, on_token)
