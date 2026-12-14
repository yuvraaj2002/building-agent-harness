"""Construct the model adapter selected for a session."""

from harness.providers.deepseek_model import DeepSeekModel
from harness.providers.model import Model
from harness.providers.ollama_model import DEFAULT_HOST, DEFAULT_MODEL, OllamaModel
from harness.providers.openrouter_model import OpenRouterModel
from harness.tools import ToolRegistry


PROVIDERS = {
    "ollama": OllamaModel,
    "openrouter": OpenRouterModel,
    "deepseek": DeepSeekModel,
}


def create_model(
    provider: str, *, model: str | None, registry: ToolRegistry,
    ollama_host: str = DEFAULT_HOST,
) -> Model:
    """Resolve a provider name without falling back to a different provider."""
    adapter = PROVIDERS.get(provider)
    if adapter is None:
        raise ValueError(f"Unknown model provider: {provider}")
    if provider == "ollama":
        return OllamaModel(registry, model=(model or DEFAULT_MODEL).strip() or DEFAULT_MODEL, host=ollama_host)
    if model is None or not model.strip():
        raise ValueError(f"An explicit model ID is required for {provider}")
    return adapter(model=model.strip())
