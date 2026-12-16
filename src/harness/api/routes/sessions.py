"""HTTP endpoints for session management, inference, and steering."""

from fastapi import APIRouter, Depends, HTTPException, Response, status
from fastapi.responses import StreamingResponse

from harness.api.deps import get_session_store
from harness.api.schemas.sessions import (
    CompactSessionResponse,
    CreateMessageRequest,
    CreateSessionRequest,
    SteerRunRequest,
    UpdateSessionModelRequest,
    UpdateSteerRequest,
)
from harness.api.services import session_runs, sessions
from harness.api.store import SessionInUseError, SessionStore
from harness.types import Session

router = APIRouter(prefix="/sessions", tags=["sessions"])


@router.post("", response_model=Session, status_code=status.HTTP_201_CREATED)
def create_session(
    body: CreateSessionRequest,
    store: SessionStore = Depends(get_session_store),
) -> Session:
    """Create a session, its worktree (if bound), and a durable start event."""
    return sessions.create_session(body, store)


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


@router.patch("/{session_id}/model", response_model=Session)
def update_session_model(
    session_id: str,
    body: UpdateSessionModelRequest,
    store: SessionStore = Depends(get_session_store),
) -> Session:
    """Select the model used for the session's subsequent queries."""
    model = body.model.strip()
    if not model:
        raise HTTPException(status_code=422, detail="model must not be blank")
    try:
        session = store.update_model(session_id, model)
    except ValueError as exc:
        raise HTTPException(422, detail=str(exc)) from exc
    except SessionInUseError:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"error": "run_in_progress"},
        ) from None
    if session is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"session not found: {session_id}",
        )
    return session


@router.post("/{session_id}/clear", response_model=Session)
def clear_session_history(
    session_id: str,
    store: SessionStore = Depends(get_session_store),
) -> Session:
    """Clear a session's messages and transcript while retaining the session."""
    try:
        session = store.clear_history(session_id)
    except SessionInUseError:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"error": "run_in_progress"},
        ) from None
    except (OSError, ValueError) as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail={"error": "transcript_clear_failed", "message": str(exc)},
        ) from exc
    if session is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"session not found: {session_id}",
        )
    return session


@router.post("/{session_id}/compact", response_model=CompactSessionResponse)
def compact_session(
    session_id: str, store: SessionStore = Depends(get_session_store),
) -> CompactSessionResponse:
    """Summarize completed turns and return prompt measurements for both versions."""
    return session_runs.compact_session(session_id, store)


@router.delete("/{session_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_session(
    session_id: str,
    store: SessionStore = Depends(get_session_store),
) -> Response:
    """Delete a session and its transcript; reject active or finishing runs."""
    try:
        deleted = store.delete(session_id)
    except SessionInUseError:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"error": "run_in_progress"},
        ) from None
    if not deleted:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"session not found: {session_id}",
        )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/{session_id}/runs/{run_id}/steer", status_code=status.HTTP_202_ACCEPTED)
def steer_run(
    session_id: str,
    run_id: str,
    body: SteerRunRequest,
    store: SessionStore = Depends(get_session_store),
) -> dict[str, str]:
    """Store one pending instruction for the specified active run."""
    if (body.session_id, body.run_id) != (session_id, run_id):
        raise HTTPException(422, detail={"error": "steer_target_mismatch"})
    content = body.content.strip()
    if not content:
        raise HTTPException(422, "content must not be blank")
    steer = store.queue_steer(session_id, run_id, content)
    if isinstance(steer, str):
        raise HTTPException(409, detail={"error": steer})
    return {"status": "pending", "run_id": run_id, "steer_id": steer.steer_id}


@router.put("/{session_id}/runs/{run_id}/steer/{steer_id}")
def update_steer(
    session_id: str,
    run_id: str,
    steer_id: str,
    body: UpdateSteerRequest,
    store: SessionStore = Depends(get_session_store),
) -> dict[str, str]:
    """Replace the instruction only if this steer is still pending."""
    content = body.content.strip()
    if not content:
        raise HTTPException(422, "content must not be blank")
    conflict = store.update_pending_steer(session_id, run_id, steer_id, content)
    if conflict is not None:
        raise HTTPException(409, detail={"error": conflict})
    return {"status": "pending", "run_id": run_id, "steer_id": steer_id}


@router.delete("/{session_id}/runs/{run_id}/steer/{steer_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_steer(
    session_id: str,
    run_id: str,
    steer_id: str,
    store: SessionStore = Depends(get_session_store),
) -> Response:
    """Remove a steer while it is still pending for this run."""
    conflict = store.delete_pending_steer(session_id, run_id, steer_id)
    if conflict is not None:
        raise HTTPException(409, detail={"error": conflict})
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/{session_id}/messages",
    response_class=StreamingResponse,
    responses={
        200: {"content": {"text/event-stream": {"schema": {"type": "string"}}}},
        400: {"description": "Empty message content"},
        404: {"description": "Session or selected skill was not found"},
        409: {"description": "Session already has a run in progress"},
        502: {"description": "Saved provider credentials could not be read"},
    },
)
def post_message(
    session_id: str,
    body: CreateMessageRequest,
    store: SessionStore = Depends(get_session_store),
) -> StreamingResponse:
    """Append a user message and stream harness events as server-sent events.

    Each frame contains an `event` name and a JSON `data` payload. A
    `run_started` frame carries the run and session IDs. The stream can include
    `thinking` and `assistant` deltas, `tool_call` and `tool_result` events,
    and `context_updated` snapshots. Watch for `done` to get the run ID,
    outcome, and token usage. An in-stream failure emits `error` before `done`.
    """
    return StreamingResponse(
        session_runs.stream_session_run(session_id, body, store),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )
