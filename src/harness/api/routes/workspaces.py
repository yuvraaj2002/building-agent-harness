"""Read-only workspace inspection endpoint."""

from fastapi import APIRouter

from harness.api.schemas.workspaces import InspectWorkspaceRequest
from harness.workspaces.inspection import WorkspaceInspection, WorkspaceInspector

router = APIRouter(prefix="/workspaces", tags=["workspaces"])


@router.post("/inspect", response_model=WorkspaceInspection)
def inspect(body: InspectWorkspaceRequest) -> WorkspaceInspection:
    """Validate a folder and report Git status when available."""
    return WorkspaceInspector(body.path).inspect()
