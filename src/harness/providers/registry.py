"""Construct the model adapter selected for a session."""

from harness.providers.chat_completion import ChatCompletionModel
from harness.providers.credentials import load_provider_credentials
from harness.providers.deepseek import DeepSeekModel
from harness.providers.groq import GroqModel
from harness.providers.openrouter import OpenRouterModel
from harness.providers.ollama import OllamaModel
from harness.tools import ToolRegistry


CLOUD_PROVIDERS: dict[str, type[ChatCompletionModel]] = {
    "openrouter": OpenRouterModel,
    "deepseek": DeepSeekModel,
    "groq": GroqModel,
    "ollama": OllamaModel,
}
DEFAULT_PROVIDER = "openrouter"
DEFAULT_MODEL = "openrouter/free"


def create_model(
    provider: str, *, model: str | None, registry: ToolRegistry,
) -> ChatCompletionModel:
    """Resolve a provider name without falling back to a different provider."""
    adapter = CLOUD_PROVIDERS.get(provider)
    if adapter is None:
        raise ValueError(f"Unknown model provider: {provider}")
    if model is None or not model.strip():
        raise ValueError(f"An explicit model ID is required for {provider}")
    if credentials := load_provider_credentials(provider):
        api_key, base_url = credentials
        return adapter(model=model, registry=registry, api_key=api_key, base_url=base_url)
    return adapter(model=model, registry=registry)


def normalize_model_id(provider: str, value: str | None) -> str | None:
    """Validate a provider model ID."""
    if value is None or not value.strip():
        raise ValueError(f"An explicit model ID is required for {provider}.")
    return value.strip()
