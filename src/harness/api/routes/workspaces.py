"""Workspace inspection and chat-history management."""

from fastapi import APIRouter, Depends, HTTPException, Query

from harness.api.deps import get_session_store
from harness.api.schemas.workspaces import InspectWorkspaceRequest
from harness.api.store import SessionInUseError, SessionStore
from harness.workspaces.inspection import WorkspaceInspection, WorkspaceInspector

router = APIRouter(prefix="/workspaces", tags=["workspaces"])


@router.post("/inspect", response_model=WorkspaceInspection)
def inspect(body: InspectWorkspaceRequest) -> WorkspaceInspection:
    """Validate a folder and report Git status when available."""
    return WorkspaceInspector(body.path).inspect()


@router.delete("")
def delete_workspace(
    path: str = Query(min_length=1, max_length=4096),
    store: SessionStore = Depends(get_session_store),
) -> dict[str, list[str]]:
    """Delete a workspace's chat histories while preserving its files."""
    try:
        deleted = store.delete_workspace(path)
    except SessionInUseError:
        raise HTTPException(409, detail={"error": "run_in_progress"}) from None
    except ValueError as exc:
        raise HTTPException(400, detail=str(exc)) from exc
    except OSError as exc:
        raise HTTPException(500, "Could not delete workspace history.") from exc
    if not deleted:
        raise HTTPException(404, "Workspace history not found.")
    return {"deleted_session_ids": deleted}
