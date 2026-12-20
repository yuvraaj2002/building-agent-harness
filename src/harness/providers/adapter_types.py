from dataclasses import dataclass
from typing import Generic, TypeVar

from pydantic import BaseModel

from harness.types import TokenUsage

Schema = TypeVar("Schema", bound=BaseModel)


@dataclass(frozen=True)
class ModelCapabilities:
    """Features exposed by a concrete provider/model adapter."""

    native_compaction: bool = False
    structured_output: bool = False
    prompt_estimation: bool = False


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
