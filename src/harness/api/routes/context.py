"""Read session context measurements without starting inference."""

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from harness.api.deps import get_session_store
from harness.api.store import SessionStore
from harness.types.context import ContextSnapshot

router = APIRouter(prefix="/sessions", tags=["context"])


class SessionContextResponse(BaseModel):
    session_id: str
    status: Literal["last_measured", "unmeasured"]
    context: ContextSnapshot | None


@router.get("/{session_id}/context", response_model=SessionContextResponse)
def get_session_context(
    session_id: str,
    store: SessionStore = Depends(get_session_store),
) -> SessionContextResponse:
    """Return the last persisted context footprint, not cumulative token usage.

    This does not recount the current history, load a model, or start a run.
    New messages/tool results and in-progress generation may make the saved
    measurement stale. Missing measurements remain unknown rather than zero.
    """
    session = store.get(session_id)
    if session is None:
        raise HTTPException(status_code=404, detail=f"session not found: {session_id}")
    return SessionContextResponse(
        session_id=session.id,
        status="last_measured" if session.context is not None else "unmeasured",
        context=session.context,
    )
