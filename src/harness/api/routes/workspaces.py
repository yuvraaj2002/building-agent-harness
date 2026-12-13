"""Read-only repository inspection endpoint."""

from fastapi import APIRouter

from harness.api.schemas import InspectWorkspaceRequest
from harness.workspaces.repository import WorkspaceInspection, inspect_workspace

router = APIRouter(prefix="/workspaces", tags=["workspaces"])


@router.post("/inspect", response_model=WorkspaceInspection)
def inspect(body: InspectWorkspaceRequest) -> WorkspaceInspection:
    return inspect_workspace(body.path)
