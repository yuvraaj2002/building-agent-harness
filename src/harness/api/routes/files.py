"""Read-only inspection of a session's workspace."""
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Query

from harness.api.deps import get_session_store
from harness.api.store import SessionStore
from harness.tools.list_files import make_list_files
from harness.tools.read_file import make_read_file
from harness.tools.registry import ToolRegistry
from harness.types.tool_result import ToolError
from harness.workspaces.repository import git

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
    store: SessionStore = Depends(get_session_store),
) -> list[str]:
    """Find tracked and non-ignored untracked files by name or relative path."""
    root = _workspace_root(session_id, store)
    needle = query.strip().casefold()
    if not needle:
        return []
    raw_paths = git(root, "ls-files", "-z", "--cached", "--others", "--exclude-standard", "--", ".")
    matches = {
        path for path in raw_paths.decode(errors="surrogateescape").split("\0")
        if needle in path.casefold() and path.isprintable()
    }

    def rank(path: str) -> tuple[bool, bool, bool, int, str, str]:
        folded = path.casefold()
        name = folded.rsplit("/", 1)[-1]
        return folded != needle, name != needle, not name.startswith(needle), len(path), folded, path

    paths = []
    for path in sorted(matches, key=rank):
        try:
            if ToolRegistry.resolve_in_workspace(root, path).is_file():
                paths.append(path)
        except (ToolError, OSError, ValueError, RuntimeError):
            continue
        if len(paths) == 50:
            break
    return paths
