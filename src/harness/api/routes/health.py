from fastapi import APIRouter
from pydantic import BaseModel, Field

router = APIRouter(tags=["health"])


class HealthResponse(BaseModel):
    status: str = Field(description="Liveness marker for the API process.")


@router.get("/health", response_model=HealthResponse)
def health() -> HealthResponse:
    """Liveness check used by local tooling and the UI bridge."""
    return HealthResponse(status="ok")
