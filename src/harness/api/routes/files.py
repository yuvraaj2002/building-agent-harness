"""Read-only inspection of a session's workspace."""
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Query

from harness.api.deps import get_session_store
from harness.api.store import SessionStore
from harness.tools.list_files import make_list_files
from harness.tools.read_file import make_read_file
from harness.types.tool_result import ToolError

router = APIRouter(prefix="/sessions", tags=["files"])


@router.get("/{session_id}/files")
def workspace_files(
    session_id: str,
    path: str = Query(".", min_length=1, max_length=4096),
    offset: int = Query(0, ge=0),
    preview: bool = False,
    store: SessionStore = Depends(get_session_store),
) -> dict:
    session = store.get(session_id)
    if session is None:
        raise HTTPException(404, "session not found")
    if not session.workspace:
        raise HTTPException(404, "session has no workspace")
    root = Path(session.workspace)
    try:
        if preview:
            return {"content": make_read_file(root)(path)}
        return make_list_files(root)(path, offset=offset)
    except FileNotFoundError as exc:
        raise HTTPException(404, str(exc)) from exc
    except (ToolError, ValueError, UnicodeError, OSError) as exc:
        raise HTTPException(422, str(exc)) from exc
