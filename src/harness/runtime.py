import json
import math
import threading
import time
from collections.abc import Callable
from queue import Empty, Queue
from typing import TypeVar

from harness.enums import RoleEnum
from harness.events import RuntimeEvent
from harness.memory.context_compaction import ContextCompaction
from harness.memory.context_management import ContextCountingUnavailable
from harness.types.context import ContextSnapshot
from harness.providers.model import Model
from harness.tools import ToolRegistry
from harness.types import Message, Session, TokenUsage, ToolCall

EventSink = Callable[[RuntimeEvent], None]
ContextPreflight = Callable[[list[Message], Callable[[ContextSnapshot], None]], bool]
CompactionPreview = Callable[[list[Message], ContextSnapshot], ContextCompaction | None]
T = TypeVar("T")
DEFAULT_MAX_STEPS = 20
DEFAULT_MAX_RUN_SECONDS = 300.0


class RunDeadlineExceeded(Exception):
    """The orchestration deadline expired; an in-flight action may still finish."""


class _RunDeadline:
    """Bound waiting and serialize shutdown against streamed token callbacks."""

    def __init__(self, seconds: float, workers: list[threading.Thread]) -> None:
        self.expires_at = time.monotonic() + seconds
        self.closed = threading.Event()
        self.event_lock = threading.Lock()
        self.workers = workers

    def check(self) -> None:
        if self.closed.is_set() or time.monotonic() >= self.expires_at:
            raise RunDeadlineExceeded()

    def close(self) -> None:
        with self.event_lock:
            self.closed.set()

    def call(self, action: Callable[[], T]) -> T:
        # A timeout ends our wait, not the worker. The runtime retains workers
        # so the API can wait for them before accepting another run.
        results: Queue[tuple[bool, object]] = Queue(maxsize=1)

        def run() -> None:
            try:
                self.check()
                results.put((True, action()))
            except BaseException as exc:
                results.put((False, exc))

        self.check()
        worker = threading.Thread(target=run, daemon=True, name="harness-operation")
        self.workers.append(worker)
        worker.start()
        try:
            ok, result = results.get(timeout=max(0, self.expires_at - time.monotonic()))
        except Empty:
            raise RunDeadlineExceeded() from None
        self.check()
        if not ok:
            raise result  # type: ignore[misc]
        return result  # type: ignore[return-value]


def _tool_call_details(calls: list[ToolCall]) -> str:
    return "\n".join(
        f"- {call.name} {json.dumps(call.arguments, sort_keys=True)}"
        for call in calls
    )


class AgentRuntime:
    """Engine that drives one bounded agent turn: model ↔ tools until a reply."""

    def __init__(
        self, model: Model, registry: ToolRegistry, *,
        max_steps: int = DEFAULT_MAX_STEPS,
        max_run_seconds: float = DEFAULT_MAX_RUN_SECONDS,
        preflight: ContextPreflight | None = None,
        preview_compaction: CompactionPreview | None = None,
    ) -> None:
        if isinstance(max_steps, bool) or not isinstance(max_steps, int) or max_steps < 1:
            raise ValueError("max_steps must be a positive integer")
        if (isinstance(max_run_seconds, bool)
                or not isinstance(max_run_seconds, (int, float))
                or not math.isfinite(max_run_seconds) or max_run_seconds <= 0):
            raise ValueError("max_run_seconds must be a positive finite number")
        self.max_steps = max_steps
        self.max_run_seconds = max_run_seconds
        self.preflight = preflight
        self.preview_compaction = preview_compaction
        self.model = model
        self.registry = registry
        self._workers: list[threading.Thread] = []
        self.last_run_usage: TokenUsage | None = None

    def is_idle(self) -> bool:
        return not any(worker.is_alive() for worker in self._workers)

    def wait_for_idle(self) -> None:
        """Wait for timed-out operations before releasing the session/client.

        Python threads cannot forcibly stop arbitrary synchronous handlers. Never
        permit a new API run to overlap one that is still finishing in the background.
        """
        for worker in self._workers:
            worker.join()

    def advance(
        self, session: Session, *, on_event: EventSink | None = None,
    ) -> list[Message]:
        """Bound model calls and wall-clock waiting; preserve incomplete actions."""
        produced: list[Message] = []
        model_responses: list[Message] = []
        self.last_run_usage = None
        deadline = _RunDeadline(self.max_run_seconds, self._workers)
        steps_used = 0
        response: Message | None = None
        pending: list[ToolCall] = []
        active_tool: ToolCall | None = None

        def emit(event_type: str, data: dict) -> None:
            if on_event is not None:
                on_event(RuntimeEvent(type=event_type, data=data))  # type: ignore[arg-type]

        def on_token(kind: str, delta: str) -> None:
            # Also abort cooperative providers (Ollama closes its stream when this
            # raises). Suppress callbacks from late, uncooperative model responses.
            with deadline.event_lock:
                deadline.check()
                if kind == "thinking":
                    emit("thinking", {"delta": delta})
                elif kind == "content":
                    emit("assistant", {"delta": delta})

        def append(message: Message, *, final_response: bool = False) -> None:
            if message.role == RoleEnum.ASSISTANT:
                emit("assistant_message", {
                    "message": message.model_dump(mode="json"),
                    "message_index": len(session.messages), "final_response": final_response,
                })
            session.append_message(message)
            produced.append(message)

        def set_context(snapshot: ContextSnapshot) -> None:
            emit("context_updated", snapshot.model_dump(mode="json"))
            session.context = snapshot
            session.touch()

        def pause_for_compaction(snapshot: ContextSnapshot) -> Message:
            notice = (
                f"Paused: context compaction is required ({snapshot.used_tokens:,} / "
                f"{snapshot.context_window:,} tokens; {snapshot.occupancy_percent:.1f}%). "
                "History has been preserved. Start a new session to continue."
            )
            message = Message(role=RoleEnum.ASSISTANT, content=notice, stop_reason="compaction_required")
            append(message)
            emit("compaction_required", {**snapshot.model_dump(mode="json"), "message": notice})
            return message

        def record_response(response: Message, measured_context: ContextSnapshot | None) -> None:
            if response.usage is not None:
                session.add_usage(
                    input_tokens=response.usage.input_tokens or 0,
                    output_tokens=response.usage.output_tokens or 0,
                )
            if measured_context is not None:
                if (response.usage is None
                        or response.usage.input_tokens != measured_context.input_tokens
                        or response.usage.output_tokens is None):
                    # Preserve the returned response without orphaning unexecuted tool requests.
                    response.skipped_tool_calls.extend(response.tool_calls)
                    response.tool_calls = []
                    response.stop_reason = "context_count_unavailable"
                    append(response)
                    raise ContextCountingUnavailable(
                        "Tokenizer/provider counts disagree or provider counts are missing. "
                        "Generation paused before tool execution; tokenizer compatibility must be rechecked."
                    )
                set_context(measured_context.model_copy(update={
                    "output_tokens": response.usage.output_tokens,
                    "measurement": "last_call",
                }))

        try:
            for step in range(1, self.max_steps + 1):
                response = None
                # Isolate the transcript from late model completions/mutations.
                history = [message.model_copy(deep=True) for message in session.messages]
                measured_context = None
                if self.preflight is not None:
                    # Collect telemetry locally. Only the runtime thread updates the session.
                    measurements: list[ContextSnapshot] = []
                    should_compact = deadline.call(lambda: self.preflight(history, measurements.append))
                    measured_context = measurements[0]
                    set_context(measured_context)
                    if should_compact:
                        notice = pause_for_compaction(measured_context)
                        if self.preview_compaction is not None:
                            emit("compaction_started", {"model": measured_context.model})
                            try:
                                summary = deadline.call(lambda: self.preview_compaction(history, measured_context))
                            except RunDeadlineExceeded:
                                notice.compaction_preview = "Compaction preview exceeded the run deadline."
                                notice.compaction_preview_status = "failed"
                                emit("compaction_failed", {"message": notice.compaction_preview})
                                raise
                            except Exception as exc:
                                notice.compaction_preview = f"Could not generate a compaction preview: {exc}"
                                notice.compaction_preview_status = "failed"
                                emit("compaction_failed", {"message": notice.compaction_preview})
                            else:
                                if summary is None:
                                    notice.compaction_preview = "No complete conversation prefix fits the compaction budget."
                                    notice.compaction_preview_status = "failed"
                                    emit("compaction_failed", {"message": notice.compaction_preview})
                                else:
                                    text = summary.to_text()
                                    emit("compaction_completed", {
                                        "summary": summary.model_dump(mode="json"),
                                        "message": text,
                                    })
                                    notice.compaction_preview = text
                                    notice.compaction_preview_status = "completed"
                        break

                def generate() -> Message:
                    nonlocal steps_used
                    steps_used += 1
                    return self.model.generate(history, on_token=on_token)

                response = deadline.call(generate)
                model_responses.append(response)
                record_response(response, measured_context)
                pending = list(response.tool_calls)

                if pending and step == self.max_steps:
                    response.skipped_tool_calls = pending
                    response.tool_calls = []
                    response.stop_reason = "budget_exhausted"
                    append(response)
                    notice = (
                        f"Stopped: model step limit reached ({step}/{self.max_steps}). "
                        "The following tool calls were requested but not executed:\n"
                        + _tool_call_details(pending)
                    )
                    append(Message(role=RoleEnum.ASSISTANT, content=notice,
                                   stop_reason="budget_exhausted", steps_used=steps_used))
                    emit("budget_exhausted", {
                        "reason": "max_steps", "steps_used": steps_used,
                        "max_steps": self.max_steps, "message": notice,
                        "skipped_tool_calls": [call.model_dump() for call in pending],
                    })
                    break

                append(response, final_response=not pending)
                while pending:
                    deadline.check()
                    active_tool = pending.pop(0)
                    call = active_tool
                    emit("tool_call", {
                        "id": call.id, "name": call.name,
                        "arguments": call.arguments,
                    })
                    tool_result = deadline.call(lambda: self.registry.execute(call))
                    content = (f"[{tool_result.error_code}] {tool_result.error}" if tool_result.error is not None
                               else str(tool_result.result))
                    tool_message = Message(role=RoleEnum.TOOL, content=content, name=call.name)
                    emit("tool_result", {
                        "tool_call_id": tool_result.tool_call_id, "name": call.name,
                        "result": tool_result.result, "error": tool_result.error,
                        "error_code": tool_result.error_code,
                        "message": tool_message.model_dump(mode="json"),
                        "message_index": len(session.messages),
                    })
                    append(tool_message)
                    active_tool = None

                if not response.tool_calls:
                    break
        except RunDeadlineExceeded:
            # Serialize the terminal event against any in-flight token callback.
            deadline.close()
            skipped = list(pending)
            if response is not None and skipped:
                skipped_ids = {id(call) for call in skipped}
                response.tool_calls = [call for call in response.tool_calls
                                       if id(call) not in skipped_ids]
                response.skipped_tool_calls.extend(skipped)
                emit("message_updated", {
                    "message": response.model_dump(mode="json"),
                    "message_index": next(i for i, m in enumerate(session.messages) if m is response),
                })
            if active_tool is not None:
                # This is an observation of uncertainty, not a claim of rollback.
                error = "Run deadline exceeded; tool result unavailable. Execution may still be finishing."
                tool_message = Message(role=RoleEnum.TOOL, name=active_tool.name,
                                       content=error, stop_reason="run_timeout")
                emit("tool_result", {
                    "tool_call_id": active_tool.id, "name": active_tool.name,
                    "result": None, "error": error, "status": "outcome_unknown",
                    "message": tool_message.model_dump(mode="json"),
                    "message_index": len(session.messages),
                })
                append(tool_message)
            notice = f"Stopped: run time limit reached ({self.max_run_seconds:g}s)."
            if skipped:
                notice += " Requested tools not executed:\n" + _tool_call_details(skipped)
            if active_tool is not None:
                notice += " An in-flight tool may still be finishing; its outcome is unknown."
            append(Message(role=RoleEnum.ASSISTANT, content=notice, stop_reason="run_timeout",
                           steps_used=steps_used))
            emit("run_timeout", {
                "reason": "max_run_seconds", "max_run_seconds": self.max_run_seconds,
                "steps_used": steps_used, "message": notice,
                "skipped_tool_calls": [call.model_dump() for call in skipped],
                "in_flight_tool_call": active_tool.model_dump() if active_tool else None,
            })
        finally:
            deadline.close()
            input_counts = [m.usage.input_tokens for m in model_responses
                            if m.usage is not None and m.usage.input_tokens is not None]
            output_counts = [m.usage.output_tokens for m in model_responses
                             if m.usage is not None and m.usage.output_tokens is not None]
            self.last_run_usage = TokenUsage(
                input_tokens=sum(input_counts) if input_counts else None,
                output_tokens=sum(output_counts) if output_counts else None,
                partial=(len(model_responses) < steps_used or not model_responses
                         or any(m.usage is None or not m.usage.complete for m in model_responses)),
            )
            # Store the turn summary separately from individual model-call usage,
            # so the UI can render it after reload without double counting.
            target = next((m for m in reversed(produced) if m.role == RoleEnum.ASSISTANT), None)
            if target is not None:
                target.run_usage = self.last_run_usage
        return produced
