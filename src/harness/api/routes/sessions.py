from __future__ import annotations

import json
import threading
from collections.abc import Iterator
from pathlib import Path
from queue import Queue
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Response, status
from fastapi.responses import StreamingResponse

from harness.api.deps import get_session_store
from harness.api.runtime_factory import build_runtime_for_session
from harness.api.schemas import CreateMessageRequest, CreateSessionRequest
from harness.api.store import SessionInUseError, SessionStore
from harness.enums import RoleEnum
from harness.events import RuntimeEvent
from harness.providers import OllamaModel
from harness.types import Message, Session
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
    """Create a new harness session and persist it in SQLite."""
    if body.repo is None:
        return store.create(model=body.model)

    assert body.baseline_sha is not None  # enforced by request validation
    session_id = str(uuid4())
    destination = workspace_root(store.db_path) / session_id
    source = create_worktree(body.repo, body.baseline_sha, body.exclude_local_changes, destination)
    try:
        return store.create(
            session_id=session_id, model=body.model, workspace=str(destination),
            source_repo=source, baseline_sha=body.baseline_sha,
        )
    except Exception:
        try:
            remove_worktree(Path(source), destination)
        except Exception as cleanup_error:
            raise HTTPException(500, f"Session save failed and worktree cleanup failed at {destination}.") from cleanup_error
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


@router.post("/{session_id}/messages")
def post_message(
    session_id: str,
    body: CreateMessageRequest,
    store: SessionStore = Depends(get_session_store),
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
    try:
        session.append_message(Message(role=RoleEnum.USER, content=text))
        store.save(session)
        runtime, model, _registry = build_runtime_for_session(
            session, max_steps=body.max_steps, max_run_seconds=body.max_run_seconds,
        )
    except Exception:
        store.end_run(session_id)
        raise

    events: Queue[RuntimeEvent | object] = Queue()
    errors: list[BaseException] = []

    outcome = {"status": "ok"}

    def on_event(event: RuntimeEvent) -> None:
        if event.type in {"budget_exhausted", "run_timeout"}:
            outcome["status"] = event.type
        events.put(event)

    def run_advance() -> None:
        try:
            runtime.advance(session, on_event=on_event)
        except BaseException as exc:  # noqa: BLE001 - delivered on the SSE channel
            errors.append(exc)
        finally:
            try:
                store.save(session)
            except Exception as exc:
                errors.append(exc)
            events.put(_SENTINEL)

    def done_payload(run_status: str) -> dict:
        return {
            "run_id": run_id, "status": run_status,
            "usage": runtime.last_run_usage.model_dump(mode="json") if runtime.last_run_usage else None,
        }

    def event_stream() -> Iterator[str]:
        worker = threading.Thread(target=run_advance, name=f"harness-run-{run_id}", daemon=True)
        try:
            yield _sse("run_started", {"run_id": run_id, "session_id": session_id})
            worker.start()
            while True:
                item = events.get()
                if item is _SENTINEL:
                    break
                assert isinstance(item, RuntimeEvent)
                yield _sse(item.type, item.data)

            worker.join(timeout=1)
            if errors:
                yield _sse("error", {"message": str(errors[0])})
                yield _sse("done", done_payload("error"))
            else:
                yield _sse("done", done_payload(outcome["status"]))
        except Exception as exc:  # noqa: BLE001 - surface stream failures on the SSE channel
            yield _sse("error", {"message": str(exc)})
            yield _sse("done", done_payload("error"))
        finally:
            def cleanup() -> None:
                if worker.ident is not None:
                    worker.join()
                runtime.wait_for_idle()
                try:
                    if isinstance(model, OllamaModel):
                        model.close()
                finally:
                    store.end_run(session_id)

            # A deadline stops waiting, but cannot kill arbitrary Python tools.
            # Retain the session lock/client until the actual operation finishes.
            if not worker.is_alive() and runtime.is_idle():
                cleanup()
            else:
                threading.Thread(target=cleanup, name=f"harness-cleanup-{run_id}", daemon=True).start()

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )
