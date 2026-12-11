"""Read session context measurements without starting inference."""

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from harness.api.deps import get_session_store
from harness.api.store import SessionStore
from harness.providers.ollama_model import DEFAULT_MODEL

router = APIRouter(prefix="/sessions", tags=["context"])


class SessionContextResponse(BaseModel):
    context_window: int | None = Field(description="Last verified effective context window in tokens.")
    cumulative_input_tokens: int = Field(description="Reported input tokens across all calls in the session.")
    cumulative_output_tokens: int = Field(description="Reported output tokens across all calls in the session.")
    model: str
    compaction_suggested: bool | None = Field(description="Compaction decision from the last saved check.")


@router.get("/{session_id}/context", response_model=SessionContextResponse)
def get_session_context(
    session_id: str,
    store: SessionStore = Depends(get_session_store),
) -> SessionContextResponse:
    """Return saved session usage and the latest context decision."""
    session = store.get(session_id)
    if session is None:
        raise HTTPException(status_code=404, detail=f"session not found: {session_id}")
    return SessionContextResponse(
        context_window=session.context.context_window if session.context else None,
        cumulative_input_tokens=session.input_tokens,
        cumulative_output_tokens=session.output_tokens,
        model=session.model or DEFAULT_MODEL,
        compaction_suggested=session.context.compaction_required if session.context else None,
    )
