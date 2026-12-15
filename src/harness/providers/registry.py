"""Construct the model adapter selected for a session."""

from harness.providers.deepseek import DeepSeekModel
from harness.providers.ollama import DEFAULT_HOST, DEFAULT_MODEL, OllamaModel
from harness.providers.openrouter import OpenRouterModel
from harness.tools import ToolRegistry


CLOUD_PROVIDERS = {
    "openrouter": OpenRouterModel,
    "deepseek": DeepSeekModel,
}


def create_model(
    provider: str, *, model: str | None, registry: ToolRegistry,
    ollama_host: str = DEFAULT_HOST,
) -> OllamaModel | OpenRouterModel | DeepSeekModel:
    """Resolve a provider name without falling back to a different provider."""
    if provider == "ollama":
        return OllamaModel(registry, model=(model or DEFAULT_MODEL).strip() or DEFAULT_MODEL, host=ollama_host)
    adapter = CLOUD_PROVIDERS.get(provider)
    if adapter is None:
        raise ValueError(f"Unknown model provider: {provider}")
    if model is None or not model.strip():
        raise ValueError(f"An explicit model ID is required for {provider}")
    return adapter(model=model, registry=registry)


def normalize_model_id(provider: str, value: str | None) -> str | None:
    """Validate the selected ID while retaining Ollama's legacy default."""
    if provider == "ollama":
        if value is None:
            return None
        if value.strip().removesuffix(":latest").casefold() != DEFAULT_MODEL.removesuffix(":latest").casefold():
            raise ValueError(f"Only {DEFAULT_MODEL} is currently supported.")
        return DEFAULT_MODEL
    if value is None or not value.strip():
        raise ValueError(f"An explicit model ID is required for {provider}.")
    return value.strip()
