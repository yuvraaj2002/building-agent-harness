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
from harness.providers.model_metadata import get_or_fetch_model_metadata
from harness.providers.registry import provider_registry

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
    summary="Create a session in a workspace",
    description=(
        "Accepts a registered workspace_id and generates a new session ID. The transcript, settings.json, "
        "metadata, and artifacts are stored in the application data directory under that workspace namespace. "
        "Creation does not select a provider or model."
    ),
    responses={404: {"description": "Workspace not found."}},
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


@router.get(
    "/{session_id}/settings", response_model=SessionSettingsResponse, response_model_exclude_unset=True,
    summary="Read saved session overrides",
    description="Returns the authoritative session settings document and its merged workspace defaults. Empty overrides mean no explicit provider/model selection.",
)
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


@router.put(
    "/{session_id}/settings", response_model=SessionSettings, response_model_exclude_unset=True,
    summary="Replace session settings",
    description=(
        "Replaces the full session override document. Omitted fields are cleared. "
        "Provider and model must be supplied together; omitting both clears the explicit selection. "
        "Credentials are application-level and are not accepted here. Changes are rejected during an active run."
    ),
    responses={403: {"description": "Settings writes require local access."},
               404: {"description": "Session not found."},
               409: {"description": "A run is in progress."},
               422: {"description": "Invalid settings or incomplete provider/model selection."}},
)
def update_session_settings(session_id: str, body: SessionSettings, request: Request,
                            store: SessionRepository = Depends(get_session_store)) -> SessionSettings:
    require_local_settings_write(request)
    try:
        with store.settings_update(session_id):
            transcript = store.open_transcript(session_id)
            settings_store = SessionSettingsStore(store.data_root)
            current = settings_store.load(transcript)
            candidate = body.model_dump(exclude_unset=True, exclude_none=True)
            if ("provider" in candidate) != ("model" in candidate):
                raise HTTPException(422, "provider and model must be selected together.")
            if "model" in candidate:
                if not candidate["model"].strip():
                    raise HTTPException(422, "model must not be blank")
                try:
                    candidate["model"] = provider_registry.normalize_model_id(candidate["provider"], candidate["model"].strip())
                except ValueError as exc:
                    raise HTTPException(422, str(exc)) from exc
                if "context_window" not in candidate or "max_output_tokens" not in candidate:
                    resolved = get_or_fetch_model_metadata(candidate["provider"], candidate["model"])
                    candidate.setdefault("context_window", resolved.context_window)
                    if "max_output_tokens" not in candidate:
                        max_output = resolved.max_output_tokens
                        if max_output >= candidate["context_window"]:
                            max_output = max(1, candidate["context_window"] // 8)
                        candidate["max_output_tokens"] = max_output
            previous = current.model_dump(exclude_unset=True, exclude_none=True)
            catalog = ToolRegistry.builtin_tool_names() | {"load_skill", "search_skills", "run_skill_script"}
            unknown = set(candidate.get("disabled_tools", [])) - catalog - set(previous.get("disabled_tools", []))
            old_approval = (previous.get("tool_approval") or {}).get("tools", [])
            new_approval = (candidate.get("tool_approval") or {}).get("tools", [])
            unknown |= set(new_approval) - catalog - set(old_approval)
            if unknown:
                raise HTTPException(422, detail=f"Unknown tool names: {', '.join(sorted(unknown))}")
            settings_store.save(transcript, SessionSettings.model_validate(candidate))
            saved = settings_store.load(transcript)
            if (previous.get("provider"), previous.get("model")) != (candidate.get("provider"), candidate.get("model")):
                # Keep selection changes, including clearing selection, in the event history.
                session = store.get(session_id)
                if session is not None:
                    session.provider = candidate.get("provider")
                    session.model = candidate.get("model")
                    session.context = None
                    session.touch()
                    store.save(session)
            return saved
    except LookupError:
        raise HTTPException(404, f"session not found: {session_id}") from None
    except SessionInUseError:
        raise HTTPException(409, detail={"error": "run_in_progress"}) from None
    except WorkspaceSettingsError as exc:
        raise HTTPException(500, str(exc)) from exc


@router.get(
    "/{session_id}", response_model=Session,
    summary="Read a session conversation",
    description="Returns the session transcript and current selection projected from settings.json. Read /settings for saved overrides and effective workspace defaults.",
)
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
    try:
        selected = SessionSettingsStore(store.data_root).load(store.open_transcript(session_id))
    except WorkspaceSettingsError as exc:
        raise HTTPException(500, str(exc)) from exc
    session.provider, session.model = selected.provider, selected.model
    return session


@router.delete(
    "/{session_id}/messages", response_model=Session,
    summary="Clear conversation history",
    description=(
        "Resets events.jsonl to the session start event, clears context and token counters, "
        "and retains the session ID, title, workspace, and settings.json. Returns 409 during a run."
    ),
    responses={404: {"description": "Session not found."}, 409: {"description": "A run is in progress."}},
)
def delete_session_messages(
    session_id: str,
    store: SessionRepository = Depends(get_session_store),
) -> Session:
    """Clear conversation history while retaining the session and its settings."""
    try:
        session = store.clear_history(session_id)
    except SessionInUseError:
        raise HTTPException(status_code=409, detail={"error": "run_in_progress"}) from None
    except (OSError, ValueError) as exc:
        raise HTTPException(status_code=500, detail={"error": "transcript_clear_failed", "message": str(exc)}) from exc
    if session is None:
        raise HTTPException(status_code=404, detail=f"session not found: {session_id}")
    return session


@router.post(
    "/{session_id}/compact", response_model=CompactSessionResponse,
    summary="Compact session history",
    description=(
        "Summarizes a completed conversation prefix using the session's saved provider/model selection, "
        "updates context state, and returns before/after prompt measurements. Requires a saved selection "
        "and returns 409 if another run is active."
    ),
    responses={404: {"description": "Session not found."}, 409: {"description": "A run is in progress."},
               422: {"description": "A provider/model selection is required or no prefix fits."}},
)
def compact_session(
    session_id: str, store: SessionRepository = Depends(get_session_store),
) -> CompactSessionResponse:
    """Summarize completed turns and return prompt measurements for both versions."""
    return session_execution_service.compact(session_id, store)


@router.delete(
    "/{session_id}", status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a session and all its data",
    description="Removes the session directory, including events.jsonl, settings.json, metadata, and stored artifacts. Returns 409 during a run.",
    responses={404: {"description": "Session not found."}, 409: {"description": "A run is in progress."}},
)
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
    summary="Run a session message",
    description=(
        "Appends a user message and streams run events. The runtime uses the provider/model saved in the session's "
        "settings.json. Save a selection through PUT /sessions/{session_id}/settings before sending a message. "
        "The run_started event records the provider/model actually used."
    ),
    responses={
        200: {"content": {"text/event-stream": {"schema": {"type": "string"}}}},
        400: {"description": "Empty message content"},
        404: {"description": "Session or selected skill was not found"},
        409: {"description": "Session already has a run in progress"},
        422: {"description": "A provider/model selection is required."},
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
    disconnected = threading.Event()
    events = await session_execution_service.stream(session_id, body, store, disconnected)
    return _SessionEventStream(events, disconnected)
