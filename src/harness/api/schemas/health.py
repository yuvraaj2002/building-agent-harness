"""HTTP models for the health router."""

from pydantic import BaseModel, Field


class HealthResponse(BaseModel):
    status: str = Field(description="Liveness marker for the API process.")
