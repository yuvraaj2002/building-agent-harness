"""Provider credential endpoints."""

from fastapi import APIRouter, Response

from harness.api.provider_key_guard import CredentialRoute
from harness.api.schemas.providers import ProviderKeyStatus, SaveProviderKeyRequest, SaveProviderKeyResponse
from harness.api.services import providers

router = APIRouter(prefix="/providers", tags=["providers"], route_class=CredentialRoute)


@router.get("/keys", response_model=list[ProviderKeyStatus], responses={
    403: {"description": "Request did not originate from the local harness"},
})
def list_provider_key_statuses(response: Response) -> list[ProviderKeyStatus]:
    """Report whether the harness can read a local credential for each provider.

    The status reflects the keyring and the environment or repository `.env`.
    This endpoint returns no secret or key reference and makes no provider calls.
    """
    response.headers["Cache-Control"] = "no-store"
    return providers.list_provider_key_statuses()


@router.post("/keys", response_model=SaveProviderKeyResponse, responses={
    400: {"description": "Invalid request"},
    401: {"description": "Provider rejected the key"},
    403: {"description": "Request did not originate from the local harness"},
    502: {"description": "Provider validation or credential storage failed"},
})
def save_provider_key(body: SaveProviderKeyRequest) -> SaveProviderKeyResponse:
    """Save or rotate a provider API key in the OS keyring.

    The local harness validates keys against the provider's models list:
    DeepSeek and Groq's `GET /models`, OpenRouter's authenticated `GET /models/user`, or
    `GET /models` on a custom endpoint. Subsequent runs use the saved key and
    endpoint. Providers without a saved key still read `DEEPSEEK_API_KEY` or
    `OPENROUTER_API_KEY` or `GROQ_API_KEY` from the environment or repository `.env`. The response
    contains an opaque vault reference.
    """
    return providers.save_provider_key(body)
