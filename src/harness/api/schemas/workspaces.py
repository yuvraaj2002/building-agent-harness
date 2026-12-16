"""HTTP models for the workspaces router."""

from pydantic import BaseModel, Field


class InspectWorkspaceRequest(BaseModel):
    path: str = Field(min_length=1, max_length=4096)
