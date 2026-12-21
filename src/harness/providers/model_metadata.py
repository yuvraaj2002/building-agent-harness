"""Local provider/model limits used for budgeting without provider round trips."""

import json
import os
from dataclasses import dataclass, field


@dataclass(frozen=True)
class ModelMetadata:
    """Configured limits, not a claim that an unknown model supports a feature.

    The fallback is a conservative deployment setting. Override it for the
    actual model's allocation; it is never inferred from the model's name.
    """

    context_window: int = 32_768
    max_output_tokens: int = 4_096
    supports_token_count_api: bool = False
    context_window_source: str = field(default="fallback", compare=False)
    max_output_tokens_source: str = field(default="fallback", compare=False)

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


# Catalog snapshots are endpoint-scoped and populated only during model discovery.
CATALOG_LIMITS: dict[tuple[str, str, str], dict[str, int]] = {}


def record_catalog_limits(provider: str, model: str, endpoint: str, entry: dict) -> None:
    """Accept positive integer limits; missing fields never imply support."""
    top = entry.get("top_provider")
    top = top if isinstance(top, dict) else {}
    candidates = {
        "context_window": entry.get("context_length") or entry.get("context_window"),
        "max_output_tokens": top.get("max_completion_tokens") or entry.get("max_completion_tokens"),
    }
    CATALOG_LIMITS[(provider, model, endpoint.rstrip("/"))] = {
        name: value for name, value in candidates.items() if type(value) is int and value > (1 if name == "context_window" else 0)
    }


def resolve_model_metadata(provider: str, model: str, endpoint: str = "") -> ModelMetadata:
    """Resolve explicit overrides > catalog > known defaults > fallback locally."""
    known = MODEL_METADATA.get((provider, model))
    configured = known or ModelMetadata()
    values = {"context_window": configured.context_window, "max_output_tokens": configured.max_output_tokens}
    sources = {name: "known" if known else "fallback" for name in values}
    for name, value in CATALOG_LIMITS.get((provider, model, endpoint.rstrip("/")), {}).items():
        values[name], sources[name] = value, "catalog"
    # Existing global environment overrides remain supported. Per-model values win.
    overrides = json.loads(os.getenv("HARNESS_MODEL_LIMITS", "{}"))
    if not isinstance(overrides, dict):
        raise ValueError("HARNESS_MODEL_LIMITS must be a JSON object")
    selected = overrides.get(f"{provider}/{model}", {})
    if not isinstance(selected, dict):
        raise ValueError("Per-model limits must be a JSON object")
    for name, env in (("context_window", "HARNESS_CONTEXT_WINDOW"), ("max_output_tokens", "HARNESS_MAX_OUTPUT_TOKENS")):
        if env in os.environ:
            values[name], sources[name] = int(os.environ[env]), "environment"
        if name in selected:
            values[name], sources[name] = selected[name], "override"
    # A partial catalog can report a window smaller than our default reserve.
    if values["max_output_tokens"] >= values["context_window"] and sources["max_output_tokens"] in {"fallback", "known", "catalog"}:
        values["max_output_tokens"] = max(1, values["context_window"] // 8)
        sources["max_output_tokens"] = "fallback"
    return ModelMetadata(
        **values, supports_token_count_api=configured.supports_token_count_api,
        context_window_source=sources["context_window"], max_output_tokens_source=sources["max_output_tokens"],
    )


@dataclass(frozen=True)
class PromptEstimate:
    """Local estimate of a serialized provider request."""

    model: str
    input_tokens: int
    context_window: int | None
    reserved_output: int
