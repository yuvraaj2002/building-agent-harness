from collections.abc import Callable
from dataclasses import dataclass
from typing import Generic, Protocol, TypeVar

from pydantic import BaseModel

from harness.types import Message, TokenUsage

# kind is "thinking" | "content"; delta is the next token/chunk text.
TokenSink = Callable[[str, str], None]
Schema = TypeVar("Schema", bound=BaseModel)


class Model(Protocol):
    """Generate the next assistant message for a session."""

    def generate(
        self,
        messages: list[Message],
        *,
        on_token: TokenSink | None = None,
        model: str | None = None,
    ) -> Message: ...


@dataclass(frozen=True)
class StructuredResult(Generic[Schema]):
    value: Schema
    usage: TokenUsage | None


@dataclass(frozen=True)
class PromptEstimate:
    model: str
    input_tokens: int
    context_window: int | None
    reserved_output: int


class StructuredModel(Protocol):
    """Optional schema-validated extraction capability."""

    def generate_structured(
        self, messages: list[Message], response_schema: type[Schema], *,
        on_token: TokenSink | None = None, model: str | None = None,
    ) -> StructuredResult[Schema]: ...
