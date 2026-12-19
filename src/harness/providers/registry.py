"""Construct model adapters selected for sessions."""

from harness.providers.chat_completion import ChatCompletionModel
from harness.providers.credentials import load_provider_credentials
from harness.providers.deepseek import DeepSeekModel
from harness.providers.groq import GroqModel
from harness.providers.openrouter import OpenRouterModel
from harness.providers.ollama import OllamaModel
from harness.tools import ToolRegistry


class ProviderRegistry:
    """Resolve provider names, validate model IDs, and construct model adapters."""

    providers: dict[str, type[ChatCompletionModel]] = {
        "openrouter": OpenRouterModel,
        "deepseek": DeepSeekModel,
        "groq": GroqModel,
        "ollama": OllamaModel,
    }
    default_provider = "openrouter"
    default_model = "openrouter/free"

    def create_model(
        self, provider: str, *, model: str | None, registry: ToolRegistry,
    ) -> ChatCompletionModel:
        """Construct the adapter for a provider without falling back."""
        adapter = self.providers.get(provider)
        if adapter is None:
            raise ValueError(f"Unknown model provider: {provider}")
        if model is None or not model.strip():
            raise ValueError(f"An explicit model ID is required for {provider}")
        if credentials := load_provider_credentials(provider):
            api_key, base_url = credentials
            return adapter(model=model, registry=registry, api_key=api_key, base_url=base_url)
        return adapter(model=model, registry=registry)

    @staticmethod
    def normalize_model_id(provider: str, value: str | None) -> str | None:
        """Validate and trim a provider model ID."""
        if value is None or not value.strip():
            raise ValueError(f"An explicit model ID is required for {provider}.")
        return value.strip()


provider_registry = ProviderRegistry()

# Compatibility exports for existing callers.
CLOUD_PROVIDERS = ProviderRegistry.providers
DEFAULT_PROVIDER = ProviderRegistry.default_provider
DEFAULT_MODEL = ProviderRegistry.default_model
create_model = provider_registry.create_model
normalize_model_id = provider_registry.normalize_model_id
