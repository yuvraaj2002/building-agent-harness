from fastapi import APIRouter

from harness.api.schemas.health import HealthResponse

router = APIRouter(tags=["health"])


@router.get("/health", response_model=HealthResponse)
def health() -> HealthResponse:
    """Liveness check used by local tooling and the UI bridge."""
    return HealthResponse(status="ok")
