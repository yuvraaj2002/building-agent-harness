"""Write-only ingestion of provider API keys."""

from collections.abc import Awaitable, Callable
from typing import Literal

import httpx
from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.routing import APIRoute
from pydantic import BaseModel, ConfigDict, Field, SecretStr, StrictBool

from harness.api.local import LOCAL_UI_ORIGINS, is_loopback
from harness.local_env import read_local_settings
from harness.providers.credentials import CredentialStorageError, load_provider_credentials, save_provider_credentials
from harness.providers.registry import CLOUD_PROVIDERS

# Models-list probes that require authentication. OpenRouter's public catalog
# accepts unauthenticated requests, so validation uses its user-filtered list.
_MODELS_LIST_PATHS = {"deepseek": "models", "openrouter": "models/user"}


class CredentialRoute(APIRoute):
    def get_route_handler(self) -> Callable[[Request], Awaitable[Response]]:
        handle = super().get_route_handler()

        async def guarded(request: Request) -> Response:
            origin = request.headers.get("origin")
            same_origin = f"{request.url.scheme}://{request.url.netloc}"
            if (
                not is_loopback(request.url.hostname)
                or request.client is None
                or not is_loopback(request.client.host)
                or (origin is not None and origin not in (*LOCAL_UI_ORIGINS, same_origin))
            ):
                raise HTTPException(403, "Provider keys can only be saved from the local harness.")
            media_type = request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
            if request.method == "POST" and media_type != "application/json":
                raise HTTPException(400, "Send provider credentials as application/json.")
            try:
                return await handle(request)
            except RequestValidationError:
                # FastAPI's default errors can include the raw request input.
                raise HTTPException(400, "Invalid provider credential request.") from None

        return guarded


router = APIRouter(prefix="/providers", tags=["providers"], route_class=CredentialRoute)


class SaveProviderKeyRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    provider: str = Field(description="Provider to configure. Use deepseek or openrouter.")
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


@router.get("/keys", response_model=list[ProviderKeyStatus], responses={
    403: {"description": "Request did not originate from the local harness"},
})
def list_provider_key_statuses(response: Response) -> list[ProviderKeyStatus]:
    """Report whether the harness can read a local credential for each provider.

    The status reflects the keyring and the environment or repository `.env`.
    This endpoint returns no secret or key reference and makes no provider calls.
    """
    response.headers["Cache-Control"] = "no-store"
    statuses = []
    for provider, adapter in CLOUD_PROVIDERS.items():
        try:
            saved = load_provider_credentials(provider)
            if saved is not None:
                _, endpoint = saved
                statuses.append(ProviderKeyStatus(
                    provider=provider, status="configured", source="keyring",
                    base_url=endpoint if endpoint != adapter.base_url else None,
                ))
                continue
            (env_key,) = read_local_settings(adapter.api_key_env)
        except (CredentialStorageError, OSError):
            statuses.append(ProviderKeyStatus(provider=provider, status="unavailable"))
            continue
        if env_key:
            statuses.append(ProviderKeyStatus(provider=provider, status="configured", source="environment"))
        else:
            statuses.append(ProviderKeyStatus(provider=provider, status="not_configured"))
    return statuses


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


def _check_key(base_url: str, path: str, api_key: str) -> None:
    try:
        with httpx.Client(timeout=5, trust_env=False, follow_redirects=False) as client:
            with client.stream("GET", f"{base_url}/{path}", headers={"Authorization": f"Bearer {api_key}"}) as response:
                status = response.status_code
    except httpx.HTTPError:
        raise HTTPException(502, "Provider validation could not reach the endpoint. Retry shortly.") from None
    if status in (401, 403):
        raise HTTPException(401, "The provider rejected the API key.")
    if not 200 <= status < 300:
        raise HTTPException(502, "Provider validation did not succeed. Check the endpoint or retry shortly.")


@router.post("/keys", response_model=SaveProviderKeyResponse, responses={
    400: {"description": "Invalid request"},
    401: {"description": "Provider rejected the key"},
    403: {"description": "Request did not originate from the local harness"},
    502: {"description": "Provider validation or credential storage failed"},
})
def save_provider_key(body: SaveProviderKeyRequest) -> SaveProviderKeyResponse:
    """Save or rotate a provider API key in the OS keyring.

    The local harness validates keys against the provider's models list:
    DeepSeek's `GET /models`, OpenRouter's authenticated `GET /models/user`, or
    `GET /models` on a custom endpoint. Subsequent runs use the saved key and
    endpoint. Providers without a saved key still read `DEEPSEEK_API_KEY` or
    `OPENROUTER_API_KEY` from the environment or repository `.env`. The response
    contains an opaque vault reference.
    """
    adapter = CLOUD_PROVIDERS.get(body.provider)
    if adapter is None:
        raise HTTPException(400, "Unsupported provider.")
    api_key = body.api_key.get_secret_value()
    if not all("!" <= char <= "~" for char in api_key):
        raise HTTPException(400, "The API key must contain printable ASCII characters without spaces.")
    base_url = adapter.base_url if body.base_url is None else _normalize_endpoint(body.base_url)
    custom = base_url != adapter.base_url
    if custom and api_key in httpx.URL(base_url).path.split("/"):
        raise HTTPException(400, "Supply the API key only in apiKey.")
    if not body.validate_key and not custom:
        raise HTTPException(400, "Skipping validation requires a custom baseUrl.")
    if body.validate_key:
        _check_key(base_url, "models" if custom else _MODELS_LIST_PATHS[body.provider], api_key)
    try:
        key_ref = save_provider_credentials(body.provider, api_key, base_url)
    except CredentialStorageError as exc:
        raise HTTPException(502, str(exc)) from None
    return SaveProviderKeyResponse(provider=body.provider, key_ref=key_ref)
