"""Read saved session context measurements without starting inference."""

from fastapi import APIRouter, Depends, HTTPException

from harness.api.deps import get_session_store
from harness.api.schemas.context import SessionContextResponse
from harness.api.store import SessionRepository
from harness.settings.session import SessionSettingsStore
from harness.settings.workspace import WorkspaceSettingsError

router = APIRouter(prefix="/sessions", tags=["context"])


@router.get(
    "/{session_id}/context", response_model=SessionContextResponse,
    summary="Read saved context measurements",
    description="Returns cumulative token usage, the latest saved context window/compaction decision, and the current saved model. Does not start inference or load conversation messages into the response.",
    responses={404: {"description": "Session not found."}},
)
def get_session_context(
    session_id: str,
    store: SessionRepository = Depends(get_session_store),
) -> SessionContextResponse:
    """Return saved session usage and the latest context decision without inference."""
    session = store.get(session_id)
    if session is None:
        raise HTTPException(status_code=404, detail=f"session not found: {session_id}")
    try:
        selected = SessionSettingsStore(store.data_root).load(store.open_transcript(session_id))
    except WorkspaceSettingsError as exc:
        raise HTTPException(500, str(exc)) from exc
    return SessionContextResponse(
        context_window=session.context.context_window if session.context else None,
        cumulative_input_tokens=session.input_tokens,
        cumulative_output_tokens=session.output_tokens,
        model=selected.model,
        compaction_suggested=session.context.compaction_required if session.context else None,
    )
