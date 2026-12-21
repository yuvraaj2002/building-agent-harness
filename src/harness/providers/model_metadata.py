"""Local provider/model limits used for budgeting without provider round trips."""

import os
from dataclasses import dataclass


@dataclass(frozen=True)
class ModelMetadata:
    """Configured limits, not a claim that an unknown model supports a feature.

    The fallback is a conservative deployment setting. Override it for the
    actual model's allocation; it is never inferred from the model's name.
    """

    context_window: int = 32_768
    max_output_tokens: int = 4_096
    supports_structured_output: bool = False
    supports_token_count_api: bool = False

    def __post_init__(self) -> None:
        if type(self.context_window) is not int or self.context_window <= 0:
            raise ValueError("context_window must be a positive integer")
        if type(self.max_output_tokens) is not int or not 0 < self.max_output_tokens < self.context_window:
            raise ValueError("max_output_tokens must be positive and smaller than context_window")


# Limits are data, not branches in token budgeting or compaction. Capability
# flags deliberately default to false until a concrete endpoint is implemented.
MODEL_METADATA: dict[tuple[str, str], ModelMetadata] = {
    ("deepseek", "deepseek-flash"): ModelMetadata(context_window=1_000_000),
    ("deepseek", "deepseek-v4-pro"): ModelMetadata(context_window=1_000_000),
    ("groq", "openai/gpt-oss-20b"): ModelMetadata(context_window=131_072),
    ("groq", "openai/gpt-oss-120b"): ModelMetadata(context_window=131_072),
}


def resolve_model_metadata(provider: str, model: str) -> ModelMetadata:
    """Resolve local limits, allowing deployment overrides even for new models."""
    configured = MODEL_METADATA.get((provider, model), ModelMetadata())
    return ModelMetadata(
        context_window=int(os.getenv("HARNESS_CONTEXT_WINDOW", configured.context_window)),
        max_output_tokens=int(os.getenv("HARNESS_MAX_OUTPUT_TOKENS", configured.max_output_tokens)),
        supports_structured_output=configured.supports_structured_output,
        supports_token_count_api=configured.supports_token_count_api,
    )


@dataclass(frozen=True)
class PromptEstimate:
    """Local estimate of a serialized provider request."""

    model: str
    input_tokens: int
    context_window: int | None
    reserved_output: int
