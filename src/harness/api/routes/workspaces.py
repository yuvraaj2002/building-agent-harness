"""Read-only repository inspection endpoint."""

from fastapi import APIRouter
from pydantic import BaseModel, Field

from harness.workspaces.repository import WorkspaceInspection, inspect_workspace

router = APIRouter(prefix="/workspaces", tags=["workspaces"])


class InspectWorkspaceRequest(BaseModel):
    path: str = Field(min_length=1, max_length=4096)


@router.post("/inspect", response_model=WorkspaceInspection)
def inspect(body: InspectWorkspaceRequest) -> WorkspaceInspection:
    return inspect_workspace(body.path)
