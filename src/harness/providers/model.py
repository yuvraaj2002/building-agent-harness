from typing import Protocol

from harness.types import Message


class Model(Protocol):
    """LLM stand-in: turn session messages into the next assistant Message."""

    def generate(self, messages: list[Message]) -> Message: ...
