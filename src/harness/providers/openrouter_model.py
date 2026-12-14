"""OpenRouter adapter scaffold implementing the harness Model protocol."""

from harness.providers.model import TokenSink
from harness.types import Message


class OpenRouterModel:
    """Hold an explicit model selection until OpenRouter inference is implemented."""

    def __init__(self, *, model: str) -> None:
        self.model = model

    def generate(
        self,
        messages: list[Message],
        *,
        on_token: TokenSink | None = None,
    ) -> Message:
        raise NotImplementedError("OpenRouter inference is not implemented yet.")
