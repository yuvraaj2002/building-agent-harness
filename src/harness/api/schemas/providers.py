"""HTTP models for provider credential setup."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, SecretStr, StrictBool


class SaveProviderKeyRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    provider: str = Field(description="Provider to configure. Use deepseek, openrouter, or groq.")
    api_key: SecretStr = Field(alias="apiKey", min_length=1, max_length=4096)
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
    status: Literal["configured", "not_configured", "unavailable"]
    source: Literal["keyring", "environment"] | None = None
    base_url: str | None = Field(default=None, serialization_alias="baseUrl")
