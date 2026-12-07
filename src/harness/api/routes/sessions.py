from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, status

from harness.api.deps import get_session_store
from harness.api.schemas import CreateSessionRequest
from harness.api.store import SessionStore
from harness.types import Session

router = APIRouter(prefix="/sessions", tags=["sessions"])


@router.post("", response_model=Session, status_code=status.HTTP_201_CREATED)
def create_session(
    body: CreateSessionRequest,
    store: SessionStore = Depends(get_session_store),
) -> Session:
    """Create a new harness session and persist it in SQLite."""
    workspace: str | None = None
    if body.repo is not None:
        repo = Path(body.repo).expanduser().resolve()
        if not repo.is_dir():
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"repo is not a directory: {repo}",
            )
        workspace = str(repo)

    return store.create(model=body.model, workspace=workspace)


@router.get("/{session_id}", response_model=Session)
def get_session(
    session_id: str,
    store: SessionStore = Depends(get_session_store),
) -> Session:
    """Fetch a persisted session by id."""
    session = store.get(session_id)
    if session is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"session not found: {session_id}",
        )
    return session
