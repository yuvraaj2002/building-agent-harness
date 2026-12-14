"""Read-only inspection of a session's workspace."""
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Query

from harness.api.deps import get_session_store, get_workspace_path_search
from harness.api.store import SessionStore
from harness.tools.list_files import make_list_files
from harness.tools.read_file import make_read_file
from harness.types.tool_result import ToolError
from harness.workspaces.path_search import WorkspacePathSearch

router = APIRouter(prefix="/sessions", tags=["files"])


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
