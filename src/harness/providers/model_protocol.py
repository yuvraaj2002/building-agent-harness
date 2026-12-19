from collections.abc import Callable
from dataclasses import dataclass
from typing import Generic, Protocol, TypeVar, runtime_checkable

from pydantic import BaseModel

from harness.types import Message, TokenUsage
from harness.types.context import ContextSnapshot

# kind is "thinking" | "content"; delta is the next token/chunk text.
TokenSink = Callable[[str, str], None]


@dataclass(frozen=True)
class ModelCapabilities:
    """Optional features exposed by a concrete provider/model adapter."""

    native_compaction: bool = False
    structured_output: bool = False
    prompt_estimation: bool = False


@runtime_checkable
class ModelCapabilitiesProvider(Protocol):
    @property
    def capabilities(self) -> ModelCapabilities: ...
ContextSink = Callable[[ContextSnapshot], None]
Schema = TypeVar("Schema", bound=BaseModel)


@runtime_checkable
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


@runtime_checkable
class StructuredModel(Protocol):
    """Optional schema-validated extraction capability."""

    def generate_structured(
        self, messages: list[Message], response_schema: type[Schema], *,
        on_token: TokenSink | None = None, model: str | None = None,
    ) -> StructuredResult[Schema]: ...


@runtime_checkable
class PromptEstimator(Protocol):
    """Optional capability for estimating a prepared request's prompt size."""

    def estimate_prompt(
        self,
        messages: list[Message],
        *,
        model: str | None = None,
        response_schema: type[Schema] | None = None,
    ) -> PromptEstimate: ...


@runtime_checkable
class ContextPreflight(Protocol):
    """Optional capability for checking a request against active context capacity."""

    def preflight(
        self,
        messages: list[Message],
        on_context: ContextSink | None = None,
        *,
        model: str | None = None,
    ) -> bool: ...
