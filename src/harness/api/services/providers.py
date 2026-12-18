"""Read, validate, and save provider credentials for the HTTP API."""

import os

import httpx
from fastapi import HTTPException

from harness.api.local import is_loopback
from harness.enums import ProviderKeySource, ProviderKeyState
from harness.api.schemas.providers import ProviderKeyStatus, SaveProviderKeyRequest, SaveProviderKeyResponse
from harness.providers.credentials import CredentialStorageError, load_provider_credentials, save_provider_credentials
from harness.providers.registry import CLOUD_PROVIDERS

# OpenRouter's public catalog accepts unauthenticated requests, so validation
# uses its user-filtered list. Ollama exposes the same path without auth locally.
_MODELS_LIST_PATHS = {
    "deepseek": "models", "openrouter": "models/user", "groq": "models", "ollama": "models",
}


class ProviderService:
    """Validate and store provider credentials."""

    def list_key_statuses(self) -> list[ProviderKeyStatus]:
        statuses: list[ProviderKeyStatus] = []
        for provider, adapter in CLOUD_PROVIDERS.items():
            try:
                saved = load_provider_credentials(provider)
                if saved is not None:
                    _, endpoint = saved
                    statuses.append(ProviderKeyStatus(
                        provider=provider, status=ProviderKeyState.CONFIGURED, source=ProviderKeySource.KEYRING,
                        base_url=endpoint if endpoint != adapter.base_url else None,
                    ))
                    continue
            except (CredentialStorageError, OSError):
                statuses.append(ProviderKeyStatus(provider=provider, status=ProviderKeyState.UNAVAILABLE))
                continue
            if os.getenv(adapter.api_key_env):
                statuses.append(ProviderKeyStatus(provider=provider, status=ProviderKeyState.CONFIGURED, source=ProviderKeySource.ENVIRONMENT))
            else:
                statuses.append(ProviderKeyStatus(provider=provider, status=ProviderKeyState.NOT_CONFIGURED))
        return statuses

    @staticmethod
    def _normalize_endpoint(value: str) -> str:
        try:
            url = httpx.URL(value)
        except httpx.InvalidURL:
            raise HTTPException(400, "Invalid provider baseUrl.") from None
        if (
            not url.host
            or not (url.scheme == "https" or (url.scheme == "http" and is_loopback(url.host)))
            or (url.port is not None and not 1 <= url.port <= 65535)
            or "@" in value.split("://", 1)[-1].split("/", 1)[0]
            or "?" in value
            or "#" in value
            or "\\" in value
        ):
            raise HTTPException(400, "Use an HTTPS or loopback HTTP baseUrl without credentials, query or fragment.")
        return str(url).rstrip("/")

    @staticmethod
    def _check_key(base_url: str, path: str, api_key: str | None) -> None:
        try:
            with httpx.Client(timeout=5, trust_env=False, follow_redirects=False) as client:
                headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
                with client.stream("GET", f"{base_url}/{path}", headers=headers) as response:
                    status = response.status_code
        except httpx.HTTPError:
            raise HTTPException(502, "Provider validation could not reach the endpoint. Retry shortly.") from None
        if status in (401, 403):
            raise HTTPException(401, "The provider rejected the API key.")
        if not 200 <= status < 300:
            raise HTTPException(502, "Provider validation did not succeed. Check the endpoint or retry shortly.")

    def save_key(self, body: SaveProviderKeyRequest) -> SaveProviderKeyResponse:
        adapter = CLOUD_PROVIDERS.get(body.provider)
        if adapter is None:
            raise HTTPException(400, "Unsupported provider.")
        api_key = body.api_key.get_secret_value() if body.api_key is not None else None
        if api_key is not None and not all("!" <= char <= "~" for char in api_key):
            raise HTTPException(400, "The API key must contain printable ASCII characters without spaces.")
        base_url = adapter.base_url if body.base_url is None else self._normalize_endpoint(body.base_url)
        custom = base_url != adapter.base_url
        local = body.provider == "ollama" and is_loopback(httpx.URL(base_url).host)
        if api_key is None and not local:
            raise HTTPException(400, "An API key is required for this provider endpoint.")
        if custom and api_key is not None and api_key in httpx.URL(base_url).path.split("/"):
            raise HTTPException(400, "Supply the API key only in apiKey.")
        if not body.validate_key and not custom:
            raise HTTPException(400, "Skipping validation requires a custom baseUrl.")
        if body.validate_key:
            self._check_key(base_url, "models" if custom else _MODELS_LIST_PATHS[body.provider], api_key)
        try:
            key_ref = save_provider_credentials(body.provider, api_key, base_url)
        except CredentialStorageError as exc:
            raise HTTPException(502, str(exc)) from None
        return SaveProviderKeyResponse(provider=body.provider, key_ref=key_ref)
