"""Construct model adapters selected for sessions."""

from harness.providers.model_adapter import ModelAdapter
from harness.providers.model_metadata import ModelMetadata
from harness.providers.credentials import load_provider_credentials
from harness.providers.adapters.deepseek_adapter import DeepSeekAdapter
from harness.providers.adapters.groq_adapter import GroqAdapter
from harness.providers.adapters.openrouter_adapter import OpenRouterAdapter
from harness.providers.adapters.ollama_adapter import OllamaAdapter
from harness.tools import ToolRegistry


class ProviderRegistry:
    """Resolve provider names, validate model IDs, and construct model adapters."""

    providers: dict[str, type[ModelAdapter]] = {
        "openrouter": OpenRouterAdapter,
        "deepseek": DeepSeekAdapter,
        "groq": GroqAdapter,
        "ollama": OllamaAdapter,
    }
    default_provider = "openrouter"
    default_model = "openrouter/free"

    def create_model(
        self, provider: str, *, model: str | None, registry: ToolRegistry,
        metadata: ModelMetadata | None = None,
    ) -> ModelAdapter:
        """Construct the adapter for a provider without falling back."""
        adapter = self.providers.get(provider)
        if adapter is None:
            raise ValueError(f"Unknown model provider: {provider}")
        if model is None or not model.strip():
            raise ValueError(f"An explicit model ID is required for {provider}")
        options = {"metadata": metadata} if metadata is not None else {}
        if credentials := load_provider_credentials(provider):
            api_key, base_url = credentials
            return adapter(model=model, registry=registry, api_key=api_key, base_url=base_url, **options)
        return adapter(model=model, registry=registry, **options)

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
