from __future__ import annotations

import json
import threading
from collections.abc import Iterator
from pathlib import Path
from queue import Queue
from uuid import uuid4

import httpx
from fastapi import APIRouter, Depends, HTTPException, Response, status
from fastapi.responses import StreamingResponse

from harness.api.deps import get_session_store
from harness.api.runtime_factory import build_runtime_for_session
from harness.api.schemas import (
    CompactSessionResponse, CreateMessageRequest, CreateSessionRequest, SteerRunRequest,
    UpdateSessionModelRequest, UpdateSteerRequest,
)
from harness.api.store import SessionInUseError, SessionStore
from harness.enums import RoleEnum
from harness.providers.chat_completion import ChatCompletionModel
from harness.providers.credentials import CredentialStorageError
from harness.runtime import ContextCountingUnavailable
from harness.session_events.events import (
    RuntimeEvent,
    SessionEventHandler,
    SessionEventType,
    TranscriptRecordingError,
)
from harness.types import Message, Session
from harness.types.steer import PendingSteer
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
) -> Session:
    """Create a session, its worktree (if bound), and a durable start event."""
    assert body.provider is not None
    session_id = str(uuid4())
    destination = None
    source = None
    if body.repo is not None:
        assert body.baseline_sha is not None
        destination = workspace_root(store.data_root) / session_id
        source = create_worktree(body.repo, body.baseline_sha, body.exclude_local_changes, destination)
    try:
        return store.create(
            session_id=session_id, model=body.model, provider=body.provider,
            workspace=str(destination) if destination is not None else None,
            source_repo=source, baseline_sha=body.baseline_sha,
        )
    except Exception:
        try:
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
    try:
        started = store.begin_run(session_id)
    except LookupError:
        raise HTTPException(404, f"session not found: {session_id}") from None
    if not started:
        raise HTTPException(409, "Wait for the current run to finish before compacting.")
    model = None
    try:
        session = store.get(session_id)
        assert session is not None
        runtime, model, _ = build_runtime_for_session(session)
        handler = SessionEventHandler(store.open_transcript(session_id), session_id=session_id, run_id=str(uuid4()))
        result = runtime.compact_session(session, on_event=handler.emit)
        if result is None:
            raise HTTPException(422, "No completed conversation prefix fits the compaction budget.")
        summary, before, after = result
        return CompactSessionResponse(before=before, after=after, summary=summary, session=session)
    except (ContextCountingUnavailable, httpx.HTTPError) as exc:
        raise HTTPException(503, str(exc)) from exc
    except TranscriptRecordingError as exc:
        raise HTTPException(500, str(exc)) from exc
    except (RuntimeError, ValueError) as exc:
        raise HTTPException(502, str(exc)) from exc
    finally:
        try:
            if isinstance(model, ChatCompletionModel):
                model.close()
        finally:
            store.end_run(session_id)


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
    text = body.content.strip()
    if not text:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="content must not be empty",
        )

    try:
        started = store.begin_run(session_id)
    except LookupError:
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
        }:
            outcome["status"] = event.type.value
        if event.type == SessionEventType.COMPACTION_FAILED or (
            event.type == SessionEventType.COMPACTION_REQUIRED and event.data.get("terminal", True)
        ):
            outcome["status"] = SessionEventType.COMPACTION_REQUIRED.value
        if not disconnected.is_set():
            events.put(event)

    handler = None
    model = None
    try:
        session = store.get(session_id)
        assert session is not None  # The run guard prevents deletion.
        turn_start = len(session.messages)
        skill_options = {"skill_name": body.skill_name} if body.skill_name is not None else {}
        runtime, model, _registry = build_runtime_for_session(
            session, max_steps=body.max_steps, max_run_seconds=body.max_run_seconds, **skill_options,
        )
        transcript = store.open_transcript(session_id)
        handler = SessionEventHandler(transcript, session_id=session_id, run_id=run_id, forward=forward)
        message = Message(role=RoleEnum.USER, content=text)
        handler.emit(RuntimeEvent(type=SessionEventType.USER_MESSAGE, data={
            "message": message.model_dump(mode="json"), "message_index": len(session.messages),
        }))
        session.append_message(message)
    except Exception as exc:
        try:
            if handler is not None:
                handler.finish_error(exc, {"run_id": run_id, "status": "error", "usage": None})
        finally:
            try:
                if isinstance(model, ChatCompletionModel):
                    model.close()
            finally:
                store.end_run(session_id)
        if isinstance(exc, ToolError):
            status_code = 404 if exc.code == "not_found" else 422
            raise HTTPException(status_code, detail=str(exc)) from exc
        if isinstance(exc, CredentialStorageError):
            raise HTTPException(502, detail=str(exc)) from None
        if isinstance(exc, TranscriptRecordingError):
            raise HTTPException(500, detail={
                "code": "transcript_recording_failed", "message": str(exc),
            }) from exc
        raise

    def done_payload(run_status: str, *, unapplied_steer: PendingSteer | None) -> dict:
        payload = {
            "run_id": run_id, "status": run_status,
            "usage": runtime.last_run_usage.model_dump(mode="json") if runtime.last_run_usage else None,
        }
        if unapplied_steer is not None:
            payload["unapplied_steer"] = unapplied_steer.content
            payload["unapplied_steer_id"] = unapplied_steer.steer_id
        return payload

    def cleanup() -> None:
        # A deadline cannot kill arbitrary Python tools. Keep the guard/client
        # until actual operations finish, independently of the SSE connection.
        try:
            runtime.wait_for_idle()
        finally:
            try:
                if isinstance(model, ChatCompletionModel):
                    model.close()
            finally:
                store.end_run(session_id)

    def run_advance() -> None:
        errors: list[BaseException] = []
        try:
            store.start_steering(session_id, run_id)
            handler.emit(RuntimeEvent(type=SessionEventType.RUN_STARTED, data={"run_id": run_id, "session_id": session_id}))
            runtime.advance(
                session, on_event=handler.emit,
                take_pending_steer=lambda: store.take_pending_steer(session_id, run_id),
            )
        except BaseException as exc:  # noqa: BLE001 - delivered on the SSE channel
            errors.append(exc)
        finally:
            unapplied_steer = store.stop_steering(session_id)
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
                    store.save(session, handler=handler)
                if errors:
                    handler.finish_error(errors[0], done_payload("error", unapplied_steer=unapplied_steer))
                else:
                    handler.emit(RuntimeEvent(
                        type=SessionEventType.DONE,
                        data=done_payload(outcome["status"], unapplied_steer=unapplied_steer),
                    ))
            except Exception as exc:
                handler.finish_error(exc, done_payload("error", unapplied_steer=unapplied_steer))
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
            handler.finish_error(exc, done_payload("error", unapplied_steer=None))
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
