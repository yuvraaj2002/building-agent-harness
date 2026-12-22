"""Workspace settings and chat-history management."""

from fastapi import APIRouter, Depends, HTTPException, Query, Request

from harness.api.deps import get_session_store
from harness.api.local import require_local_settings_write
from harness.api.store import SessionInUseError, SessionRepository
from harness.settings.workspace import WorkspaceSettings, WorkspaceSettingsError, WorkspaceSettingsStore
from harness.tools import ToolRegistry
from harness.workspaces.inspection import WorkspaceInspector

router = APIRouter(prefix="/workspaces", tags=["workspaces"])


@router.get("/settings", response_model=WorkspaceSettings)
def get_workspace_settings(
    path: str = Query(min_length=1, max_length=4096),
    store: SessionRepository = Depends(get_session_store),
) -> WorkspaceSettings:
    """Return workspace settings, or defaults if none have been saved."""
    workspace = WorkspaceInspector(path).directory
    try:
        return WorkspaceSettingsStore(store.data_root).load(workspace)
    except WorkspaceSettingsError as exc:
        raise HTTPException(500, detail=str(exc)) from exc


@router.put("/settings", response_model=WorkspaceSettings)
def update_workspace_settings(
    body: WorkspaceSettings,
    request: Request,
    path: str = Query(min_length=1, max_length=4096),
    store: SessionRepository = Depends(get_session_store),
) -> WorkspaceSettings:
    """Replace workspace settings for subsequent runs; omitted tool_approval resets to never."""
    require_local_settings_write(request)
    workspace = WorkspaceInspector(path).directory
    try:
        settings_store = WorkspaceSettingsStore(store.data_root)
        current = settings_store.load(workspace)
        # Obsolete names may round-trip in the same field, but not be newly added.
        catalog = ToolRegistry.builtin_tool_names()
        unknown = set(body.disabled_tools) - catalog - set(current.disabled_tools)
        unknown |= set(body.tool_approval.tools) - catalog - set(current.tool_approval.tools)
        if unknown:
            raise HTTPException(422, detail=f"Unknown tool names: {', '.join(sorted(unknown))}")
        settings_store.save(workspace, body)
    except WorkspaceSettingsError as exc:
        raise HTTPException(500, detail=str(exc)) from exc
    return body


@router.delete("")
def delete_workspace(
    path: str = Query(min_length=1, max_length=4096),
    store: SessionRepository = Depends(get_session_store),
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
