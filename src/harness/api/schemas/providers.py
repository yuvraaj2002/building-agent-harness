"""HTTP models for provider credential setup and model catalogs."""


from pydantic import BaseModel, ConfigDict, Field, SecretStr, StrictBool

from harness.enums import ProviderKeySource, ProviderKeyState


class SaveProviderKeyRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    provider: str = Field(description="Provider to configure. Use deepseek, openrouter, groq, or ollama.")
    api_key: SecretStr | None = Field(
        default=None, alias="apiKey", min_length=1, max_length=4096,
        description="Provider API key. Optional for local Ollama endpoints.",
    )
    base_url: str | None = Field(
        default=None, alias="baseUrl", max_length=2048,
        description="Optional API root, including any version prefix. Use HTTPS or loopback HTTP.",
    )
    validate_key: StrictBool = Field(
        default=True, alias="validate", description="Set to false to skip the probe for a custom baseUrl.",
    )


class SaveProviderKeyResponse(BaseModel):
    ok: bool = True
    provider: str
    key_ref: str = Field(serialization_alias="keyRef")


class ProviderKeyStatus(BaseModel):
    provider: str
    status: ProviderKeyState
    source: ProviderKeySource | None = None
    base_url: str | None = Field(default=None, serialization_alias="baseUrl")


class ProviderCatalogModel(BaseModel):
    context_window: int = Field(default=32768, serialization_alias="contextWindow")
    max_output_tokens: int = Field(default=4096, serialization_alias="maxOutputTokens")
    context_window_source: str = Field(default="fallback", serialization_alias="contextWindowSource")
    max_output_tokens_source: str = Field(default="fallback", serialization_alias="maxOutputTokensSource")

    provider: str
    model_id: str = Field(alias="modelId")
    display_name: str = Field(alias="displayName")
    available: bool
    configured: bool
    capabilities: list[str] = Field(default_factory=list)
    status: str


class ProviderCatalogProvider(BaseModel):
    provider: str
    display_name: str = Field(alias="displayName")
    configured: bool
    available: bool
    status: str
    models: list[ProviderCatalogModel]


class ProviderCatalogResponse(BaseModel):
    providers: list[ProviderCatalogProvider]
