from dataclasses import dataclass


@dataclass(frozen=True)
class ModelCapabilities:
    """Features exposed by a concrete provider/model adapter."""

    native_compaction: bool = False
    prompt_estimation: bool = False


@dataclass(frozen=True)
class PromptEstimate:
    model: str
    input_tokens: int
    context_window: int | None
    reserved_output: int
