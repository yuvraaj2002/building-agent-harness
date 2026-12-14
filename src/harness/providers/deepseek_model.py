"""Direct DeepSeek adapter scaffold implementing the harness Model protocol."""

from harness.providers.model import TokenSink
from harness.types import Message


class DeepSeekModel:
    """Hold an explicit model selection until DeepSeek inference is implemented."""

    def __init__(self, *, model: str) -> None:
        self.model = model

    def generate(
        self,
        messages: list[Message],
        *,
        on_token: TokenSink | None = None,
    ) -> Message:
        raise NotImplementedError("DeepSeek inference is not implemented yet.")
