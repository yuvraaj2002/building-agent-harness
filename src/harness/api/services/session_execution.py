"""Run inference and compaction for API sessions."""

from __future__ import annotations

import json
import threading
from collections.abc import Iterator
from pathlib import Path
from queue import Queue
from uuid import uuid4

import httpx
from fastapi import HTTPException, status

from harness.api.runtime_factory import build_runtime_for_session
from harness.api.schemas.sessions import CompactSessionResponse, CreateMessageRequest
from harness.api.store import SessionRepository
from harness.enums import RoleEnum
from harness.providers.model_adapter import ModelAdapter
from harness.providers.credentials import CredentialStorageError
from harness.runtime import ContextCountingUnavailable
from harness.providers.registry import provider_registry
from harness.settings import SettingsError, SettingsStore
from harness.settings.workspace import WorkspaceSettingsError, WorkspaceSettingsStore
from harness.session_events.events import (
    RuntimeEvent,
    SessionEventHandler,
    SessionEventType,
    TranscriptRecordingError,
)
from harness.types import Message
from harness.types.steer import PendingSteer
from harness.types.tool_result import ToolError

_SENTINEL = object()


def _load_disabled_tools(workspace: str | None, store: SessionRepository) -> tuple[str, ...]:
    if not workspace:
        return ()
    settings = WorkspaceSettingsStore(store.data_root).load(Path(workspace))
    return tuple(settings.disabled_tools)


class SessionExecutionService:
    """Run inference and compaction for API sessions."""

    @staticmethod
    def _sse(event: str, data: dict) -> str:
        payload = json.dumps(data, default=str)
        return f"event: {event}\ndata: {payload}\n\n"

    @staticmethod
    def _close_model(model: ModelAdapter | None) -> None:
        close = getattr(model, "close", None)
        if close is not None:
            close()

    def compact(self, session_id: str, store: SessionRepository) -> CompactSessionResponse:
        try:
            started = store.reserve_run(session_id)
        except LookupError:
            raise HTTPException(404, f"session not found: {session_id}") from None
        if not started:
            raise HTTPException(409, "Wait for the current run to finish before compacting.")
        model = None
        try:
            session = store.get(session_id)
            assert session is not None
            runtime, model, _ = build_runtime_for_session(
                session, disabled_tools=_load_disabled_tools(session.workspace, store),
            )
            handler = SessionEventHandler(store.open_transcript(session_id), session_id=session_id, run_id=str(uuid4()))
            result = runtime.compact_session(session, on_event=handler.emit)
            if result is None:
                raise HTTPException(422, "No completed conversation prefix fits the compaction budget.")
            summary, before, after = result
            return CompactSessionResponse(before=before, after=after, summary=summary, session=session)
        except (ContextCountingUnavailable, httpx.HTTPError) as exc:
            raise HTTPException(503, str(exc)) from exc
        except (TranscriptRecordingError, WorkspaceSettingsError) as exc:
            raise HTTPException(500, str(exc)) from exc
        except (RuntimeError, ValueError) as exc:
            raise HTTPException(502, str(exc)) from exc
        finally:
            try:
                SessionExecutionService._close_model(model)
            finally:
                store.release_run(session_id)

    def stream(self, session_id: str, body: CreateMessageRequest, store: SessionRepository) -> Iterator[str]:
        """Start a run synchronously so setup failures can still return HTTP errors."""
        text = body.content.strip()
        if not text:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="content must not be empty",
            )

        try:
            started = store.reserve_run(session_id)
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
            # Get session against the session id
            session = store.get(session_id)
            assert session is not None  # The run guard prevents deletion.
            turn_start = len(session.messages)
            # Loadding the settings of harness from settings.json file
            limits = SettingsStore().load().agent
            run_session = session
            
            # If provider and model are sent as per message overrides then use them
            if body.provider is not None or body.model is not None:
                provider = body.provider or session.provider
                model_id = provider_registry.normalize_model_id(provider, (body.model or session.model or "").strip())
                run_session = session.model_copy(update={"provider": provider, "model": model_id})
            
            # Snapshot the workspace policy before starting a run or writing to its transcript.
            runtime, model, _registry = build_runtime_for_session(
                run_session, max_steps=limits.max_steps, max_run_seconds=limits.max_run_seconds,
                skill_names=body.skill_names,
                disabled_tools=_load_disabled_tools(session.workspace, store),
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
                    SessionExecutionService._close_model(model)
                finally:
                    store.release_run(session_id)
            if isinstance(exc, (SettingsError, WorkspaceSettingsError)):
                raise HTTPException(500, detail=str(exc)) from exc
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
                    SessionExecutionService._close_model(model)
                finally:
                    store.release_run(session_id)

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

        return self._stream_events(events, disconnected)

    def _stream_events(self, events: Queue[RuntimeEvent | object], disconnected: threading.Event) -> Iterator[str]:
        try:
            while True:
                item = events.get()
                if item is _SENTINEL:
                    break
                assert isinstance(item, RuntimeEvent)
                yield self._sse(item.type.value, item.data)
        finally:
            disconnected.set()
