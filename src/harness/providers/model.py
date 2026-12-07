from collections.abc import Callable
from typing import Protocol

from harness.types import Message

# kind is "thinking" | "content"; delta is the next token/chunk text.
TokenSink = Callable[[str, str], None]


class Model(Protocol):
    """LLM stand-in: turn session messages into the next assistant Message."""

    def generate(
        self,
        messages: list[Message],
        *,
        on_token: TokenSink | None = None,
    ) -> Message: ...
