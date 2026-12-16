"""Read-only repository inspection endpoint."""

from fastapi import APIRouter

from harness.api.schemas.workspaces import InspectWorkspaceRequest
from harness.workspaces.repository import WorkspaceInspection, inspect_workspace

router = APIRouter(prefix="/workspaces", tags=["workspaces"])


@router.post("/inspect", response_model=WorkspaceInspection)
def inspect(body: InspectWorkspaceRequest) -> WorkspaceInspection:
    """Inspect a local Git repository for session setup without changing its files."""
    return inspect_workspace(body.path)
