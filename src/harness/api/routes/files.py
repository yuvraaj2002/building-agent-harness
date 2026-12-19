"""Read-only inspection of a session's workspace."""

from fastapi import APIRouter, Depends, Query
from fastapi.responses import FileResponse

from harness.api.deps import get_session_store, get_workspace_path_search
from harness.api.services.files import WorkspaceFileService
from harness.api.services.workspace_changes import WorkspaceChangesService
from harness.api.services.workspace_diff import WorkspaceDiffService
from harness.api.store import SessionRepository
from harness.workspaces.path_search import WorkspacePathSearch

router = APIRouter(prefix="/sessions", tags=["files"])
file_service = WorkspaceFileService()
changes_service = WorkspaceChangesService()
diff_service = WorkspaceDiffService()


@router.get("/{session_id}/files/changes")
def list_workspace_changes(
    session_id: str,
    store: SessionRepository = Depends(get_session_store),
) -> dict:
    """List changed workspace files relative to Git HEAD."""
    return changes_service.list(session_id, store)


@router.get("/{session_id}/files/diff")
def get_workspace_file_diff(
    session_id: str,
    path: str = Query(min_length=1, max_length=4096),
    store: SessionRepository = Depends(get_session_store),
) -> dict:
    """Return the diff for one workspace file."""
    return diff_service.get(session_id, store, path)


@router.get("/{session_id}/files")
def workspace_files(
    session_id: str,
    path: str = Query(".", min_length=1, max_length=4096),
    offset: int = Query(0, ge=0),
    store: SessionRepository = Depends(get_session_store),
) -> dict:
    """List workspace files recursively under a directory."""
    return file_service.read(session_id, store, path, offset)


@router.get("/{session_id}/files/content")
def workspace_file_content(
    session_id: str,
    path: str = Query(min_length=1, max_length=4096),
    store: SessionRepository = Depends(get_session_store),
) -> dict:
    """Read one workspace text file."""
    return file_service.content(session_id, store, path)


@router.get("/{session_id}/files/image", responses={
    200: {"content": {"image/*": {}}, "description": "Image bytes for the read-only file viewer"},
    404: {"description": "Session, workspace, or image not found"},
    413: {"description": "Image exceeds the preview size limit"},
    415: {"description": "File is not a supported image type"},
    422: {"description": "Path escapes the workspace or is not a regular file"},
})
def workspace_image(
    session_id: str,
    path: str = Query(min_length=1, max_length=4096),
    store: SessionRepository = Depends(get_session_store),
) -> FileResponse:
    """Serve a workspace image inline for the read-only file viewer."""
    target, media_type = file_service.resolve_image(session_id, store, path)
    return FileResponse(
        target,
        media_type=media_type,
        headers={
            "Cache-Control": "no-store",
            "Content-Security-Policy": "sandbox",
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.get("/{session_id}/files/search")
def search_workspace_paths(
    session_id: str,
    query: str = Query(min_length=1, max_length=4096),
    limit: int = Query(50, ge=1, le=50),
    include_directories: bool = False,
    store: SessionRepository = Depends(get_session_store),
    path_search: WorkspacePathSearch = Depends(get_workspace_path_search),
) -> list[str]:
    """Find paths by name or relative path in the session's watched FFF index."""
    return file_service.search(session_id, store, path_search, query, limit, include_directories)
