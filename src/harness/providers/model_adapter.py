from collections.abc import Callable
from typing import Protocol, runtime_checkable

from harness.providers.model_metadata import ModelMetadata
from harness.types import Message
from harness.types.context import ContextSnapshot

# kind is "thinking" | "content"; delta is the next token/chunk text.
TokenSink = Callable[[str, str], None]
ContextSink = Callable[[ContextSnapshot], None]


@runtime_checkable
class ModelAdapter(Protocol):
    """Single provider adapter interface exposed to the agent runtime."""

    @property
    def metadata(self) -> ModelMetadata: ...

    def generate(
        self,
        messages: list[Message],
        *,
        on_token: TokenSink | None = None,
        model: str | None = None,
    ) -> Message: ...
