"""Provider credential endpoints."""

from fastapi import APIRouter, Response

from harness.api.provider_key_guard import CredentialRoute
from harness.api.schemas.providers import ProviderCatalogResponse, ProviderKeyStatus, SaveProviderKeyRequest, SaveProviderKeyResponse
from harness.api.services.providers import ProviderService

router = APIRouter(prefix="/providers", tags=["providers"], route_class=CredentialRoute)
provider_service = ProviderService()


@router.get("/keys", response_model=list[ProviderKeyStatus], responses={
    403: {"description": "Request did not originate from the local harness"},
})
def list_provider_key_statuses(response: Response) -> list[ProviderKeyStatus]:
    """Report whether the harness can read a local credential for each provider.

    The status reflects the keyring and the backend process environment.
    This endpoint returns no secret or key reference and makes no provider calls.
    """
    response.headers["Cache-Control"] = "no-store"
    return provider_service.list_key_statuses()


@router.get("/models", response_model=ProviderCatalogResponse, responses={
    403: {"description": "Request did not originate from the local harness"},
})
def list_provider_models(response: Response) -> ProviderCatalogResponse:
    """Return provider/model metadata without credentials or upstream payloads."""
    response.headers["Cache-Control"] = "no-store"
    return provider_service.model_catalog()


@router.post("/keys", response_model=SaveProviderKeyResponse, responses={
    400: {"description": "Invalid request"},
    401: {"description": "Provider rejected the key"},
    403: {"description": "Request did not originate from the local harness"},
    502: {"description": "Provider validation or credential storage failed"},
})
def save_provider_key(body: SaveProviderKeyRequest) -> SaveProviderKeyResponse:
    """Save or rotate provider credentials and endpoints.

    The local harness validates keys against the provider's models list:
    DeepSeek and Groq's `GET /models`, OpenRouter's authenticated `GET /models/user`, or
    `GET /models` on a custom endpoint. Ollama local endpoints do not require a key.
    Subsequent runs use the saved key and endpoint. Providers without a saved key still
    read their documented environment variable from the backend process environment.
    The response contains an opaque vault reference.
    """
    return provider_service.save_key(body)
