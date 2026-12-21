"""Read, validate, save credentials, and discover provider models."""

import json
import os
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import httpx
from fastapi import HTTPException

from harness.api.local import is_loopback
from harness.enums import ProviderKeySource, ProviderKeyState
from harness.api.schemas.providers import (
    ProviderCatalogModel,
    ProviderCatalogProvider,
    ProviderCatalogResponse,
    ProviderKeyStatus,
    SaveProviderKeyRequest,
    SaveProviderKeyResponse,
)
from harness.providers.credentials import CredentialStorageError, ProviderCredentials
from harness.providers.registry import provider_registry
from harness.providers.model_metadata import record_catalog_limits, resolve_model_metadata

# OpenRouter's public catalog accepts unauthenticated requests, so validation
# uses its user-filtered list. Ollama exposes the same path without auth locally.
_MODELS_LIST_PATHS = {
    "deepseek": "models", "openrouter": "models/user", "groq": "models", "ollama": "models",
}
_DISCOVERY_TIMEOUT = httpx.Timeout(connect=0.5, read=1.5, write=1.0, pool=0.5)
_MAX_DISCOVERY_BYTES = 1_000_000
_PROVIDER_NAMES = {
    "openrouter": "OpenRouter", "deepseek": "DeepSeek", "groq": "Groq", "ollama": "Ollama",
}
_STATIC_MODELS = {
    "openrouter": [("openrouter/free", "OpenRouter Free")],
    "deepseek": [("deepseek-flash", "DeepSeek Flash"), ("deepseek-v4-pro", "DeepSeek V4 Pro")],
    "groq": [("openai/gpt-oss-20b", "GPT-OSS 20B"), ("openai/gpt-oss-120b", "GPT-OSS 120B")],
    "ollama": [("llama3.2", "Llama 3.2")],
}


def _display_name(model_id: str, value: Any = None) -> str:
    if isinstance(value, str) and value.strip():
        return value.strip()
    return model_id.rsplit("/", 1)[-1].replace("-", " ").replace("_", " ").title()


def _is_chat_model(entry: dict[str, Any], model_id: str) -> bool:
    lowered = model_id.lower()
    if any(term in lowered for term in ("embedding", "whisper", "moderation", "safety", "tts", "speech")):
        return False
    architecture = entry.get("architecture")
    if isinstance(architecture, dict):
        output_modalities = architecture.get("output_modalities")
        if isinstance(output_modalities, list) and output_modalities and "text" not in output_modalities:
            return False
    return True


def _capabilities(entry: dict[str, Any]) -> list[str]:
    capabilities = ["chat"]
    supported = entry.get("supported_parameters")
    if isinstance(supported, list) and "tools" in supported:
        capabilities.append("tools")
    if isinstance(supported, list) and any(isinstance(item, str) and "reason" in item for item in supported):
        capabilities.append("reasoning")
    return capabilities


class ProviderService:
    """Validate and store provider credentials."""

    def list_key_statuses(self) -> list[ProviderKeyStatus]:
        statuses: list[ProviderKeyStatus] = []
        for provider, adapter in provider_registry.providers.items():
            try:
                saved = ProviderCredentials.load(provider)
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
    def _configuration(provider: str, adapter: type) -> tuple[str | None, str, bool, bool]:
        """Return key, endpoint, configured, and storage-unavailable state without exposing them."""
        try:
            saved = ProviderCredentials.load(provider)
        except (CredentialStorageError, OSError):
            return None, adapter.base_url, False, True
        if saved is not None:
            return saved[0], saved[1], True, False
        key = os.getenv(adapter.api_key_env)
        return key, adapter.base_url, bool(key), False

    @staticmethod
    def _fetch_models(base_url: str, path: str, api_key: str | None) -> list[dict[str, Any]] | None:
        headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
        try:
            with httpx.Client(timeout=_DISCOVERY_TIMEOUT, trust_env=False, follow_redirects=False) as client:
                with client.stream("GET", f"{base_url}/{path}", headers=headers) as response:
                    if not 200 <= response.status_code < 300:
                        return None
                    payload = bytearray()
                    for chunk in response.iter_bytes():
                        payload.extend(chunk)
                        if len(payload) > _MAX_DISCOVERY_BYTES:
                            return None
            value = json.loads(payload)
        except (httpx.HTTPError, ValueError, TypeError):
            return None
        if not isinstance(value, dict):
            return None
        entries = value.get("data")
        if not isinstance(entries, list):
            entries = value.get("models")
        if not isinstance(entries, list):
            return None
        return [entry for entry in entries if isinstance(entry, dict)]

    @classmethod
    def _discover_provider(cls, provider: str, adapter: type, key: str | None, endpoint: str, configured: bool) -> tuple[bool, list[ProviderCatalogModel]]:
        # Public OpenRouter metadata and local Ollama metadata are useful without a saved key.
        if provider not in {"openrouter", "ollama"} and not configured:
            return False, []
        entries = cls._fetch_models(endpoint, "models", key)
        if entries is None:
            return False, []
        models: list[ProviderCatalogModel] = []
        for entry in entries:
            model_id = entry.get("id") or entry.get("name") or entry.get("model")
            if not isinstance(model_id, str) or not model_id.strip() or not _is_chat_model(entry, model_id):
                continue
            model_id = model_id.strip()
            record_catalog_limits(provider, model_id, endpoint, entry)
            models.append(ProviderCatalogModel(
                provider=provider,
                modelId=model_id,
                displayName=_display_name(model_id, entry.get("name")),
                available=True,
                configured=configured,
                capabilities=_capabilities(entry),
                status="available" if configured or provider == "ollama" else "not_configured",
            ))
        return True, models

    @classmethod
    def _catalog_provider(cls, provider: str, adapter: type) -> ProviderCatalogProvider:
        key, endpoint, configured, storage_unavailable = cls._configuration(provider, adapter)
        discovered = False
        discovered_models: list[ProviderCatalogModel] = []
        if not storage_unavailable:
            discovered, discovered_models = cls._discover_provider(provider, adapter, key, endpoint, configured)
        model_map = {model.model_id: model for model in discovered_models}
        for model_id, display_name in _STATIC_MODELS[provider]:
            if model_id not in model_map:
                available = (provider == "deepseek" and configured) or (provider == "openrouter" and discovered)
                status = "unavailable" if storage_unavailable else (
                    "available" if available and (configured or provider == "ollama") else "not_configured" if not configured else "offline"
                )
                model_map[model_id] = ProviderCatalogModel(
                    provider=provider,
                    modelId=model_id,
                    displayName=display_name,
                    available=available,
                    configured=configured,
                    capabilities=["chat", "tools"],
                    status=status,
                )
        for model in model_map.values():
            limits = resolve_model_metadata(provider, model.model_id, endpoint)
            model.context_window = limits.context_window
            model.max_output_tokens = limits.max_output_tokens
            model.context_window_source = limits.context_window_source
            model.max_output_tokens_source = limits.max_output_tokens_source
        available = discovered or (provider == "deepseek" and configured)
        status = "unavailable" if storage_unavailable else (
            "not_configured" if not configured else "available" if available else "offline"
        )
        return ProviderCatalogProvider(
            provider=provider,
            displayName=_PROVIDER_NAMES[provider],
            configured=configured,
            available=available,
            status=status,
            models=list(model_map.values()),
        )

    @staticmethod
    def _failed_catalog_provider(provider: str) -> ProviderCatalogProvider:
        return ProviderCatalogProvider(
            provider=provider,
            displayName=_PROVIDER_NAMES[provider],
            configured=False,
            available=False,
            status="unavailable",
            models=[ProviderCatalogModel(
                provider=provider,
                modelId=model_id,
                displayName=display_name,
                available=False,
                configured=False,
                capabilities=["chat", "tools"],
                status="unavailable",
            ) for model_id, display_name in _STATIC_MODELS[provider]],
        )

    def model_catalog(self) -> ProviderCatalogResponse:
        """Discover independent provider catalogs without returning credentials or upstream errors."""
        with ThreadPoolExecutor(max_workers=len(provider_registry.providers)) as executor:
            futures = [
                (provider, executor.submit(self._catalog_provider, provider, adapter))
                for provider, adapter in provider_registry.providers.items()
            ]
            providers = []
            for provider, future in futures:
                try:
                    providers.append(future.result())
                except Exception:
                    providers.append(self._failed_catalog_provider(provider))
        return ProviderCatalogResponse(providers=providers)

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
        adapter = provider_registry.providers.get(body.provider)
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
            key_ref = ProviderCredentials.save(body.provider, api_key, base_url)
        except CredentialStorageError as exc:
            raise HTTPException(502, str(exc)) from None
        return SaveProviderKeyResponse(provider=body.provider, key_ref=key_ref)
