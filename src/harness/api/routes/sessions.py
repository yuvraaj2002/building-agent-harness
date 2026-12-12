from __future__ import annotations

import json
import threading
from collections.abc import Iterator
from pathlib import Path
from queue import Queue
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Response, status
from fastapi.responses import StreamingResponse

from harness.api.deps import get_session_store, get_transcript_store
from harness.api.runtime_factory import build_runtime_for_session
from harness.api.schemas import CreateMessageRequest, CreateSessionRequest, UpdateSessionModelRequest
from harness.api.store import SessionInUseError, SessionStore
from harness.enums import RoleEnum
from harness.providers import OllamaModel
from harness.session_events import TranscriptStore
from harness.session_events.events import (
    RuntimeEvent,
    SessionEventHandler,
    SessionEventType,
    TranscriptRecordingError,
)
from harness.types import Message, Session
from harness.types.tool_result import ToolError
from harness.workspaces.manager import create_worktree, remove_worktree, workspace_root

router = APIRouter(prefix="/sessions", tags=["sessions"])

_SENTINEL = object()


def _sse(event: str, data: dict) -> str:
    payload = json.dumps(data, default=str)
    return f"event: {event}\ndata: {payload}\n\n"


@router.post("", response_model=Session, status_code=status.HTTP_201_CREATED)
def create_session(
    body: CreateSessionRequest,
    store: SessionStore = Depends(get_session_store),
    transcripts: TranscriptStore = Depends(get_transcript_store),
) -> Session:
    """Create a session, its worktree (if bound), and a durable start event."""
    session_id = str(uuid4())
    destination = None
    source = None
    transcript = None
    if body.repo is not None:
        assert body.baseline_sha is not None
        destination = workspace_root(store.db_path) / session_id
        source = create_worktree(body.repo, body.baseline_sha, body.exclude_local_changes, destination)
    try:
        if destination is not None and transcripts.data_root.resolve().is_relative_to(destination.resolve()):
            raise ValueError("transcript data directory must be outside the session worktree")
        transcript = transcripts.open_session(workspace_root=source, session_id=session_id)
        SessionEventHandler(transcript, session_id=session_id).emit(RuntimeEvent(type=SessionEventType.SESSION_STARTED, data={
            "session_id": session_id,
            "source_repo": source,
            "workspace": str(destination) if destination is not None else None,
            "baseline_sha": body.baseline_sha,
            "model": body.model,
        }))
        return store.create(
            session_id=session_id, model=body.model,
            workspace=str(destination) if destination is not None else None,
            source_repo=source, baseline_sha=body.baseline_sha,
        )
    except Exception:
        try:
            if transcript is not None:
                transcript.path.unlink(missing_ok=True)
            if source is not None and destination is not None:
                remove_worktree(Path(source), destination)
        except Exception as cleanup_error:
            raise HTTPException(500, "Session creation failed and resource cleanup failed.") from cleanup_error
        raise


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
    transcripts: TranscriptStore = Depends(get_transcript_store),
) -> Session:
    """Clear a session's messages and transcript while retaining the session."""
    try:
        session = store.clear_history(
            session_id,
            before_commit=lambda current: transcripts.open_session(
                workspace_root=current.source_repo or current.workspace,
                session_id=current.id,
            ).clear(),
        )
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


@router.delete("/{session_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_session(
    session_id: str,
    store: SessionStore = Depends(get_session_store),
    transcripts: TranscriptStore = Depends(get_transcript_store),
) -> Response:
    """Delete a session and its transcript; reject active or finishing runs."""
    session = store.get(session_id)
    transcript_path = (
        transcripts.session_path(workspace_root=session.source_repo or session.workspace, session_id=session_id)
        if session is not None else None
    )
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
    if transcript_path is not None:
        transcript_path.unlink(missing_ok=True)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/{session_id}/messages")
def post_message(
    session_id: str,
    body: CreateMessageRequest,
    store: SessionStore = Depends(get_session_store),
    transcripts: TranscriptStore = Depends(get_transcript_store),
) -> StreamingResponse:
    """Append a user message, run AgentRuntime, stream harness events as SSE."""
    text = body.content.strip()
    if not text:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="content must not be empty",
        )

    session = store.get(session_id)
    if session is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"session not found: {session_id}",
        )

    try:
        started = store.begin_run(session_id)
    except LookupError:
        # Deletion may win after get(), but before acquiring the run guard.
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"session not found: {session_id}",
        ) from None
    if not started:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"error": "run_in_progress"},
        )

    run_id = str(uuid4())
    events: Queue[RuntimeEvent | object] = Queue()
    disconnected = threading.Event()
    outcome = {"status": "ok"}

    def forward(event: RuntimeEvent) -> None:
        if event.type in {
            SessionEventType.BUDGET_EXHAUSTED,
            SessionEventType.RUN_TIMEOUT,
            SessionEventType.COMPACTION_REQUIRED,
        }:
            outcome["status"] = event.type.value
        if not disconnected.is_set():
            events.put(event)

    turn_start = len(session.messages)
    handler = None
    model = None
    try:
        skill_options = {"skill_name": body.skill_name} if body.skill_name is not None else {}
        runtime, model, _registry = build_runtime_for_session(
            session, max_steps=body.max_steps, max_run_seconds=body.max_run_seconds, **skill_options,
        )
        transcript = transcripts.open_session(
            workspace_root=session.source_repo or session.workspace, session_id=session_id,
        )
        handler = SessionEventHandler(transcript, session_id=session_id, run_id=run_id, forward=forward)
        message = Message(role=RoleEnum.USER, content=text)
        handler.emit(RuntimeEvent(type=SessionEventType.USER_MESSAGE, data={
            "message": message.model_dump(mode="json"), "message_index": len(session.messages),
        }))
        session.append_message(message)
        store.save(session)
    except Exception as exc:
        try:
            if handler is not None:
                handler.finish_error(exc, {"run_id": run_id, "status": "error", "usage": None})
        finally:
            try:
                if isinstance(model, OllamaModel):
                    model.close()
            finally:
                store.end_run(session_id)
        if isinstance(exc, ToolError):
            status_code = 404 if exc.code == "not_found" else 422
            raise HTTPException(status_code, detail=str(exc)) from exc
        if isinstance(exc, TranscriptRecordingError):
            raise HTTPException(500, detail={
                "code": "transcript_recording_failed", "message": str(exc),
            }) from exc
        raise

    def done_payload(run_status: str) -> dict:
        return {
            "run_id": run_id, "status": run_status,
            "usage": runtime.last_run_usage.model_dump(mode="json") if runtime.last_run_usage else None,
        }

    def cleanup() -> None:
        # A deadline cannot kill arbitrary Python tools. Keep the guard/client
        # until actual operations finish, independently of the SSE connection.
        try:
            runtime.wait_for_idle()
        finally:
            try:
                if isinstance(model, OllamaModel):
                    model.close()
            finally:
                store.end_run(session_id)

    def run_advance() -> None:
        errors: list[BaseException] = []
        try:
            handler.emit(RuntimeEvent(type=SessionEventType.RUN_STARTED, data={"run_id": run_id, "session_id": session_id}))
            runtime.advance(session, on_event=handler.emit)
        except BaseException as exc:  # noqa: BLE001 - delivered on the SSE channel
            errors.append(exc)
        finally:
            try:
                store.save(session)
            except Exception as exc:
                errors.append(exc)
            try:
                # Runtime finalization adds run_usage to the last assistant message.
                if not handler.failed:
                    for index in range(len(session.messages) - 1, turn_start - 1, -1):
                        message = session.messages[index]
                        if message.role == RoleEnum.ASSISTANT:
                            handler.emit(RuntimeEvent(type=SessionEventType.MESSAGE_UPDATED, data={
                                "message_index": index, "message": message.model_dump(mode="json"),
                            }))
                            break
                if errors:
                    handler.finish_error(errors[0], done_payload("error"))
                else:
                    handler.emit(RuntimeEvent(type=SessionEventType.DONE, data=done_payload(outcome["status"])))
            except Exception as exc:
                handler.finish_error(exc, done_payload("error"))
            finally:
                if runtime.is_idle():
                    try:
                        cleanup()
                    finally:
                        events.put(_SENTINEL)
                else:
                    events.put(_SENTINEL)
                    cleanup()

    worker = threading.Thread(target=run_advance, name=f"harness-run-{run_id}", daemon=True)
    try:
        worker.start()
    except Exception as exc:
        try:
            handler.finish_error(exc, done_payload("error"))
        finally:
            cleanup()
        raise

    def event_stream() -> Iterator[str]:
        try:
            while True:
                item = events.get()
                if item is _SENTINEL:
                    break
                assert isinstance(item, RuntimeEvent)
                yield _sse(item.type.value, item.data)
        finally:
            disconnected.set()

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )
