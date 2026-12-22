"""Workspace registration, settings, and chat-history management."""

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field

from harness.api.deps import get_session_store
from harness.api.local import require_local_settings_write
from harness.api.store import SessionInUseError, SessionRepository
from harness.settings.workspace import (
    WorkspaceSettings,
    WorkspaceSettingsError,
    WorkspaceSettingsNotFoundError,
    WorkspaceSettingsStore,
)
from harness.tools import ToolRegistry
from harness.workspaces.inspection import WorkspaceInspection, WorkspaceInspector

router = APIRouter(prefix="/workspaces", tags=["workspaces"])


class RegisterWorkspaceRequest(BaseModel):
    path: str = Field(min_length=1, max_length=4096)


class RegisteredWorkspace(WorkspaceInspection):
    id: str
    settings: WorkspaceSettings


@router.post("", response_model=RegisteredWorkspace)
def register_workspace(
    body: RegisterWorkspaceRequest,
    request: Request,
    store: SessionRepository = Depends(get_session_store),
) -> RegisteredWorkspace:
    """Inspect a workspace and initialize settings if it has none."""
    require_local_settings_write(request)
    inspector = WorkspaceInspector(body.path)
    inspection = inspector.inspect()
    try:
        workspace_id, settings = WorkspaceSettingsStore(store.data_root).register(inspector.directory)
    except WorkspaceSettingsError as exc:
        raise HTTPException(500, detail=str(exc)) from exc
    return RegisteredWorkspace(id=workspace_id, settings=settings, **inspection.model_dump())


@router.get("/{workspace_id}/settings", response_model=WorkspaceSettings)
def get_workspace_settings(
    workspace_id: str,
    store: SessionRepository = Depends(get_session_store),
) -> WorkspaceSettings:
    """Return settings for a known workspace ID, even if its folder is unavailable."""
    try:
        return WorkspaceSettingsStore(store.data_root).load_by_id(workspace_id)
    except WorkspaceSettingsNotFoundError:
        raise HTTPException(404, "Workspace not found.") from None
    except WorkspaceSettingsError as exc:
        raise HTTPException(500, detail=str(exc)) from exc


@router.put("/{workspace_id}/settings", response_model=WorkspaceSettings)
def update_workspace_settings(
    workspace_id: str,
    body: WorkspaceSettings,
    request: Request,
    store: SessionRepository = Depends(get_session_store),
) -> WorkspaceSettings:
    """Replace settings for subsequent runs in a known workspace."""
    require_local_settings_write(request)
    try:
        settings_store = WorkspaceSettingsStore(store.data_root)
        current = settings_store.load_by_id(workspace_id)
        # Obsolete names may round-trip in the same field, but not be newly added.
        catalog = ToolRegistry.builtin_tool_names()
        unknown = set(body.disabled_tools) - catalog - set(current.disabled_tools)
        unknown |= set(body.tool_approval.tools) - catalog - set(current.tool_approval.tools)
        if unknown:
            raise HTTPException(422, detail=f"Unknown tool names: {', '.join(sorted(unknown))}")
        settings_store.save_by_id(workspace_id, body)
    except WorkspaceSettingsNotFoundError:
        raise HTTPException(404, "Workspace not found.") from None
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
