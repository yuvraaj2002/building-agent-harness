"""Read-only inspection of a session's workspace."""
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import FileResponse

from harness.api.deps import get_session_store, get_workspace_path_search
from harness.api.store import SessionStore
from harness.tools.list_files import make_list_files
from harness.tools.read_file import make_read_file
from harness.tools.registry import ToolRegistry
from harness.types.tool_result import ToolError
from harness.workspaces.path_search import WorkspacePathSearch

router = APIRouter(prefix="/sessions", tags=["files"])

_IMAGE_MEDIA_TYPES = {
    ".avif": "image/avif",
    ".bmp": "image/bmp",
    ".gif": "image/gif",
    ".ico": "image/x-icon",
    ".jpeg": "image/jpeg",
    ".jpg": "image/jpeg",
    ".png": "image/png",
    ".svg": "image/svg+xml",
    ".webp": "image/webp",
}
MAX_IMAGE_PREVIEW_BYTES = 25 * 1024 * 1024


def _workspace_root(session_id: str, store: SessionStore) -> Path:
    session = store.get(session_id)
    if session is None:
        raise HTTPException(404, "session not found")
    if not session.workspace:
        raise HTTPException(404, "session has no workspace")
    return Path(session.workspace).resolve()


@router.get("/{session_id}/files")
def workspace_files(
    session_id: str,
    path: str = Query(".", min_length=1, max_length=4096),
    offset: int = Query(0, ge=0),
    preview: bool = False,
    store: SessionStore = Depends(get_session_store),
) -> dict:
    root = _workspace_root(session_id, store)
    try:
        if preview:
            return {"content": make_read_file(root)(path)}
        return make_list_files(root)(path, offset=offset)
    except FileNotFoundError as exc:
        raise HTTPException(404, str(exc)) from exc
    except (ToolError, ValueError, UnicodeError, OSError) as exc:
        raise HTTPException(422, str(exc)) from exc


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
    store: SessionStore = Depends(get_session_store),
) -> FileResponse:
    """Serve a workspace image inline for the read-only file viewer."""
    root = _workspace_root(session_id, store)
    try:
        target = ToolRegistry.resolve_in_workspace(root, path)
    except (ToolError, ValueError, OSError) as exc:
        raise HTTPException(422, str(exc)) from exc
    media_type = _IMAGE_MEDIA_TYPES.get(target.suffix.lower())
    if media_type is None:
        raise HTTPException(415, "Unsupported image type.")
    if not target.exists():
        raise HTTPException(404, f"file not found: {path}")
    if not target.is_file():
        raise HTTPException(422, f"not a file: {path}")
    if target.stat().st_size > MAX_IMAGE_PREVIEW_BYTES:
        raise HTTPException(413, "Image is too large to preview.")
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
    store: SessionStore = Depends(get_session_store),
    path_search: WorkspacePathSearch = Depends(get_workspace_path_search),
) -> list[str]:
    """Find paths by name or relative path in the session's watched FFF index."""
    root = _workspace_root(session_id, store)
    # A partial name like "[slug" is a literal path query, rather than a glob.
    needle = query.strip().casefold().replace("[", r"\[")
    if not needle:
        return []
    try:
        return path_search.search(root, needle, limit, include_directories)
    except (OSError, RuntimeError, ValueError) as exc:
        raise HTTPException(503, f"Workspace search unavailable. {exc}") from exc
