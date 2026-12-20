from collections.abc import Callable
from typing import Protocol, TypeVar, runtime_checkable

from pydantic import BaseModel

from harness.providers.adapter_types import ModelCapabilities, PromptEstimate, StructuredResult
from harness.types import Message
from harness.types.context import ContextSnapshot

# kind is "thinking" | "content"; delta is the next token/chunk text.
TokenSink = Callable[[str, str], None]
ContextSink = Callable[[ContextSnapshot], None]
Schema = TypeVar("Schema", bound=BaseModel)


@runtime_checkable
class ModelAdapter(Protocol):
    """Single provider adapter interface exposed to the agent runtime."""

    @property
    def capabilities(self) -> ModelCapabilities: ...

    def generate(
        self,
        messages: list[Message],
        *,
        on_token: TokenSink | None = None,
        model: str | None = None,
    ) -> Message: ...

    def generate_structured(
        self,
        messages: list[Message],
        response_schema: type[Schema],
        *,
        on_token: TokenSink | None = None,
        model: str | None = None,
    ) -> StructuredResult[Schema]: ...

    def estimate_prompt(
        self,
        messages: list[Message],
        *,
        model: str | None = None,
        response_schema: type[Schema] | None = None,
    ) -> PromptEstimate: ...

    def preflight(
        self,
        messages: list[Message],
        on_context: ContextSink | None = None,
        *,
        model: str | None = None,
    ) -> bool: ...
