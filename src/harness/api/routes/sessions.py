"""HTTP endpoints for session management and inference."""

import threading
from collections.abc import AsyncIterator

import anyio
from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from fastapi.responses import StreamingResponse
from starlette.types import Receive, Scope, Send

from harness.api.deps import get_session_store
from harness.api.schemas.sessions import (
    CompactSessionResponse,
    CreateMessageRequest,
    CreateSessionRequest,
    UpdateSessionRequest,
)
from harness.api.services.session_creation import SessionCreationService
from harness.api.services.session_execution import SessionExecutionService
from harness.settings.workspace import (
    WorkspaceSettings, WorkspaceSettingsError, WorkspaceSettingsNotFoundError, WorkspaceSettingsStore,
)
from harness.settings.session import SessionSettings, SessionSettingsResponse, SessionSettingsStore
from harness.api.local import require_local_settings_write
from harness.tools import ToolRegistry
from harness.api.store import SessionInUseError, SessionRepository
from harness.types import Session

router = APIRouter(prefix="/sessions", tags=["sessions"])
session_creation_service = SessionCreationService()
session_execution_service = SessionExecutionService()


class _SessionEventStream(StreamingResponse):
    def __init__(self, events: AsyncIterator[str], disconnected: threading.Event) -> None:
        super().__init__(
            events,
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "Connection": "keep-alive",
                "X-Accel-Buffering": "no",
            },
        )
        self.disconnected = disconnected

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        # Listen even on ASGI 2.4+, where StreamingResponse otherwise relies on
        # send failures. There may be nothing to send while waiting for approval.
        async with anyio.create_task_group() as tasks:
            async def watch_disconnect() -> None:
                await self.listen_for_disconnect(receive)
                self.disconnected.set()
                tasks.cancel_scope.cancel()

            tasks.start_soon(watch_disconnect)
            try:
                await self.stream_response(send)
            except OSError:
                # ASGI may report a closed connection through send first.
                pass
            finally:
                self.disconnected.set()
                tasks.cancel_scope.cancel()

        if self.background is not None:
            await self.background()


@router.post(
    "",
    response_model=Session,
    response_model_exclude={"context"},
    status_code=status.HTTP_201_CREATED,
)
def create_session(
    body: CreateSessionRequest,
    store: SessionRepository = Depends(get_session_store),
) -> Session:
    """Create a workspace-bound session and persist its start event."""
    try:
        return session_creation_service.create(body, store)
    except WorkspaceSettingsNotFoundError:
        raise HTTPException(status_code=404, detail="Workspace not found.") from None
    except WorkspaceSettingsError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@router.get("/{session_id}/settings", response_model=SessionSettingsResponse, response_model_exclude_unset=True)
def get_session_settings(
    session_id: str, store: SessionRepository = Depends(get_session_store),
) -> SessionSettingsResponse:
    """Return saved overrides and effective settings, including inherited defaults."""
    try:
        session = store.get(session_id)
        if session is None:
            raise LookupError(session_id)
        transcript = store.open_transcript(session_id)
        overrides = SessionSettingsStore(store.data_root).load(transcript)
        defaults = (
            WorkspaceSettingsStore(store.data_root).load(session.workspace)
            if session.workspace else WorkspaceSettings()
        )
        return SessionSettingsResponse(overrides=overrides, effective=overrides.effective(defaults))
    except LookupError:
        raise HTTPException(404, f"session not found: {session_id}") from None
    except WorkspaceSettingsError as exc:
        raise HTTPException(500, str(exc)) from exc


@router.put("/{session_id}/settings", response_model=SessionSettings, response_model_exclude_unset=True)
def update_session_settings(session_id: str, body: SessionSettings, request: Request,
                            store: SessionRepository = Depends(get_session_store)) -> SessionSettings:
    require_local_settings_write(request)
    try:
        transcript = store.open_transcript(session_id)
        settings_store = SessionSettingsStore(store.data_root)
        current = settings_store.load(transcript)
        candidate = body.model_dump(exclude_unset=True, exclude_none=True)
        previous = current.model_dump(exclude_unset=True, exclude_none=True)
        catalog = ToolRegistry.builtin_tool_names()
        unknown = set(candidate.get("disabled_tools", [])) - catalog - set(previous.get("disabled_tools", []))
        old_approval = (previous.get("tool_approval") or {}).get("tools", [])
        new_approval = (candidate.get("tool_approval") or {}).get("tools", [])
        unknown |= set(new_approval) - catalog - set(old_approval)
        if unknown:
            raise HTTPException(422, detail=f"Unknown tool names: {', '.join(sorted(unknown))}")
        settings_store.save(transcript, body)
        return settings_store.load(transcript)
    except LookupError:
        raise HTTPException(404, f"session not found: {session_id}") from None
    except WorkspaceSettingsError as exc:
        raise HTTPException(500, str(exc)) from exc


@router.get("/{session_id}", response_model=Session)
def get_session(
    session_id: str,
    store: SessionRepository = Depends(get_session_store),
) -> Session:
    """Fetch a persisted session by id."""
    session = store.get(session_id)
    if session is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"session not found: {session_id}",
        )
    return session


@router.patch("/{session_id}", response_model=Session)
def update_session(
    session_id: str,
    body: UpdateSessionRequest,
    store: SessionRepository = Depends(get_session_store),
) -> Session:
    """Select the model used for the session's subsequent queries."""
    model = body.model.strip()
    if not model:
        raise HTTPException(status_code=422, detail="model must not be blank")
    try:
        session = store.update_model(session_id, model, body.provider)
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


@router.delete("/{session_id}/messages", response_model=Session)
def delete_session_messages(
    session_id: str,
    store: SessionRepository = Depends(get_session_store),
) -> Session:
    """Delete a session's messages and transcript while retaining the session."""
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
    session_id: str, store: SessionRepository = Depends(get_session_store),
) -> CompactSessionResponse:
    """Summarize completed turns and return prompt measurements for both versions."""
    return session_execution_service.compact(session_id, store)


@router.delete("/{session_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_session(
    session_id: str,
    store: SessionRepository = Depends(get_session_store),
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
async def post_message(
    session_id: str,
    body: CreateMessageRequest,
    store: SessionRepository = Depends(get_session_store),
) -> StreamingResponse:
    """Append a user message and stream harness events as server-sent events.

    Each frame contains an `event` name and a JSON `data` payload. A
    `run_started` frame carries the run and session IDs. The stream can include
    `thinking` and `assistant` deltas, `tool_call` and `tool_result` events,
    `tool_approval_requested` and `tool_approval_resolved` events, and
    `context_updated` snapshots. Watch for `done` to get the run ID, outcome,
    and token usage. An in-stream failure emits `error` before `done`.
    """
    print("UV : Message recieved with skill names,message, provider and model id")
    disconnected = threading.Event()
    events = await session_execution_service.stream(session_id, body, store, disconnected)
    return _SessionEventStream(events, disconnected)
