"""Run inference and compaction for API sessions."""

from __future__ import annotations

import asyncio
import json
import threading
from collections.abc import AsyncIterator, Callable
from pathlib import Path
from uuid import uuid4

import httpx
from fastapi import HTTPException, status
from starlette.concurrency import run_in_threadpool

from harness.tools.approvals import ApprovalOutcome
from harness.tools.run_skill_script import build_skill_script_approval_metadata
from harness.api.runtime_factory import build_runtime_for_session
from harness.api.schemas.sessions import CompactSessionResponse, CreateMessageRequest
from harness.api.store import SessionRepository
from harness.enums import RoleEnum
from harness.providers.credentials import CredentialStorageError
from harness.runtime import ContextCountingUnavailable
from harness.providers.registry import provider_registry
from harness.settings.workspace import WorkspaceSettings, WorkspaceSettingsError, WorkspaceSettingsStore
from harness.settings.session import SessionSettingsStore
from harness.session_events.events import (
    RuntimeEvent,
    SessionEventHandler,
    SessionEventType,
    TranscriptRecordingError,
)
from harness.types import Message, ToolCall
from harness.types.steer import PendingSteer
from harness.types.tool_result import ToolError

def _load_workspace_settings(workspace: str | None, store: SessionRepository) -> WorkspaceSettings:
    if not workspace:
        return WorkspaceSettings()
    return WorkspaceSettingsStore(store.data_root).load(Path(workspace))


def _session_title(text: str) -> str:
    normalized = " ".join(text.split())
    if len(normalized) <= 80:
        return normalized
    boundary = normalized.rfind(" ", 0, 81)
    return (normalized[:boundary] if boundary > 0 else normalized[:80]).rstrip()


class SessionExecutionService:
    """Run inference and compaction for API sessions."""

    @staticmethod
    def _sse(event: str, data: dict) -> str:
        payload = json.dumps(data, default=str)
        return f"event: {event}\ndata: {payload}\n\n"

    @staticmethod
    def _close_resources(resources) -> None:
        close = getattr(resources, "close", None)
        if close is not None:
            close()

    def compact(self, session_id: str, store: SessionRepository) -> CompactSessionResponse:
        try:
            started = store.reserve_run_if_free(session_id)
        except LookupError:
            raise HTTPException(404, f"session not found: {session_id}") from None
        if not started:
            raise HTTPException(409, "Wait for the current run to finish before compacting.")
        resources = None
        try:
            session = store.get(session_id)
            assert session is not None
            defaults = _load_workspace_settings(session.workspace, store)
            saved = SessionSettingsStore(store.data_root).load(store.open_transcript(session_id))
            if saved.provider is None or saved.model is None:
                raise HTTPException(422, "Select a provider and model before running this session.")
            session.provider, session.model = saved.provider, saved.model
            settings = saved.effective(defaults)
            runtime, resources, _ = build_runtime_for_session(
                session, max_steps=settings.agent.max_steps, max_run_seconds=settings.agent.max_run_seconds,
                disabled_tools=tuple(settings.disabled_tools),
                session_settings=saved,
                workspace_settings=defaults,
                data_dir=store.data_root,
            )
            run_id = str(uuid4())
            handler = SessionEventHandler(store.open_transcript(session_id), session_id=session_id, run_id=run_id)
            handler.emit(RuntimeEvent(type=SessionEventType.RUN_STARTED, data={
                "run_id": run_id, "session_id": session_id,
                "provider": session.provider, "model": session.model,
                "kind": "compaction",
            }))
            result = runtime.compact_session(session, on_event=handler.emit)
            if result is None:
                raise HTTPException(422, "No completed conversation prefix fits the compaction budget.")
            summary, before, after = result
            session.touch()
            store.save(session, handler=handler)
            return CompactSessionResponse(before=before, after=after, summary=summary, session=session)
        except (ContextCountingUnavailable, httpx.HTTPError) as exc:
            raise HTTPException(503, str(exc)) from exc
        except (TranscriptRecordingError, WorkspaceSettingsError) as exc:
            raise HTTPException(500, str(exc)) from exc
        except (RuntimeError, ValueError) as exc:
            raise HTTPException(502, str(exc)) from exc
        finally:
            try:
                SessionExecutionService._close_resources(resources)
            finally:
                store.release_run(session_id)

    async def stream(
        self, session_id: str, body: CreateMessageRequest, store: SessionRepository,
        disconnected: threading.Event,
    ) -> AsyncIterator[str]:
        """Complete setup before sending headers, then deliver events without blocking ASGI receive."""
        loop = asyncio.get_running_loop()
        events: asyncio.Queue[RuntimeEvent | None] = asyncio.Queue()

        def publish(event: RuntimeEvent | None) -> None:
            if not disconnected.is_set():
                try:
                    loop.call_soon_threadsafe(events.put_nowait, event)
                except RuntimeError:
                    if not loop.is_closed():
                        raise
                    disconnected.set()

        try:
            await run_in_threadpool(self._start_run, session_id, body, store, disconnected, publish)
        except BaseException:
            disconnected.set()
            raise
        return self._stream_events(events)

    # This is the method that is responsible for preparing the things before the runtime loop can begin
    def _start_run(
        self, session_id: str, body: CreateMessageRequest, store: SessionRepository,
        disconnected: threading.Event, publish: Callable[[RuntimeEvent | None], None],
    ) -> None:
        """Prepare this session's run, then start the runtime loop.

        In simple terms:
        - Strip whitespace from the message and reject it if nothing remains.
        - Reserve the session so another run cannot start at the same time.
          The reservation is held in the session store's ``_busy`` map; at first
          it marks the session as busy before the run ID is registered.
        - Load the session, its ``settings.json`` overrides, and the workspace
          defaults. Session overrides take precedence for agent limits, disabled
          tools, and tool approval policy. The provider and model must be set in
          the session settings.
        - Build the runtime for this session. This creates the model adapter and
          tool registry and configures the runtime with the selected model,
          requested skills, enabled tools, and run limits.
        - Open the session transcript and create an event handler. It records
          events in ``events.jsonl`` and forwards them for the UI stream.
        - Create and append the user message to the session.
        - Start a worker thread. It registers the run ID for steering, emits the
          run-started event, and calls ``runtime.advance()`` to run the turn.
        """
        text = body.content.strip()
        if not text:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="content must not be empty",
            )

        try:
            # Reserving the current run if it is free otherwise we will not let this run go further
            started = store.reserve_run_if_free(session_id)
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
            publish(event)

        handler = None
        resources = None
        try:
            # Get session against the session id
            session = store.get(session_id)
            assert session is not None  # The run guard prevents deletion.
            turn_start = len(session.messages)
            # Snapshot workspace settings before writing to the transcript.
            saved_settings = SessionSettingsStore(store.data_root).load(store.open_transcript(session_id))
            workspace_defaults = _load_workspace_settings(session.workspace, store)
            settings = saved_settings.effective(workspace_defaults)
            provider = saved_settings.provider
            model_id = saved_settings.model
            if provider is None or model_id is None:
                raise HTTPException(422, "Select a provider and model before running this session.")
            model_id = provider_registry.normalize_model_id(provider, model_id.strip())
            run_session = session.model_copy(update={"provider": provider, "model": model_id})
            limits = settings.agent
            approval_policy = settings.tool_approval
            runtime, resources, tool_registry = build_runtime_for_session(
                run_session, max_steps=limits.max_steps, max_run_seconds=limits.max_run_seconds,
                skill_names=body.skill_names,
                disabled_tools=tuple(settings.disabled_tools),
                session_settings=saved_settings,
                workspace_settings=workspace_defaults,
                data_dir=store.data_root,
            )
            transcript = store.open_transcript(session_id)
            handler = SessionEventHandler(transcript, session_id=session_id, run_id=run_id, forward=forward)
            message = Message(role=RoleEnum.USER, content=text)
            handler.emit(RuntimeEvent(type=SessionEventType.USER_MESSAGE, data={
                "message": message.model_dump(mode="json"), "message_index": len(session.messages),
            }))
            first_user_message = not session.title_generated and not any(
                message.role == RoleEnum.USER for message in session.messages
            )
            session.append_message(message)
            if first_user_message:
                session.title = _session_title(text)
                session.title_generated = True
                store.save(session, handler=handler)
        except Exception as exc:
            try:
                if handler is not None:
                    handler.finish_error(exc, {"run_id": run_id, "status": "error", "usage": None})
            finally:
                try:
                    SessionExecutionService._close_resources(resources)
                finally:
                    store.release_run(session_id)
            if isinstance(exc, WorkspaceSettingsError):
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
                    SessionExecutionService._close_resources(resources)
                finally:
                    store.release_run(session_id)

        def approve_tool(call: ToolCall, expires_at: float) -> ApprovalOutcome:
            if not approval_policy.requires_approval(call.name):
                return "approved"

            scope = {"session_id": session_id, "run_id": run_id, "tool_call_id": call.id}
            approval_data: dict[str, object] = {
                **scope,
                "name": call.name,
                "arguments": call.arguments,
            }
            if call.name == "run_skill_script":
                approval_data.update(
                    build_skill_script_approval_metadata(
                        getattr(tool_registry, "skills_registry", None),
                        call.arguments,
                    )
                )

            def announce(approval_id: str) -> None:
                handler.emit(RuntimeEvent(type=SessionEventType.TOOL_APPROVAL_REQUESTED, data={
                    **approval_data, "approval_id": approval_id,
                }))

            approval_id, decision = store.approvals.wait_for_decision(
                session_id, run_id, expires_at, disconnected, announce,
            )
            if approval_id is not None:
                handler.emit(RuntimeEvent(type=SessionEventType.TOOL_APPROVAL_RESOLVED, data={
                    **scope, "approval_id": approval_id, "decision": decision,
                }))
            return decision

        def run_advance() -> None:
            errors: list[BaseException] = []
            try:
                store.start_steering(session_id, run_id)
                handler.emit(RuntimeEvent(type=SessionEventType.RUN_STARTED, data={
                    "run_id": run_id, "session_id": session_id,
                    "provider": run_session.provider, "model": run_session.model,
                }))
                approval_options = (
                    {"approve_tool": approve_tool}
                    if approval_policy.mode == "always" or (
                        approval_policy.mode == "selected" and approval_policy.tools
                    ) else {}
                )
                runtime.advance(
                    session, on_event=handler.emit,
                    take_pending_steer=lambda: store.take_pending_steer(session_id, run_id),
                    **approval_options,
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
                            publish(None)
                    else:
                        publish(None)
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

    async def _stream_events(self, events: asyncio.Queue[RuntimeEvent | None]) -> AsyncIterator[str]:
        while (event := await events.get()) is not None:
            yield self._sse(event.type.value, event.data)
