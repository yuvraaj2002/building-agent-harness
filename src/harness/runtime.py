import json
import math
import re
import threading
import time
from collections.abc import Callable
from concurrent.futures import Future, wait
from typing import TypeVar

from harness.enums import RoleEnum
from harness.memory.context_compaction import ContextCompaction
from harness.providers.model_adapter import ModelAdapter
from harness.session_events.events import RuntimeEvent, SessionEventType
from harness.tools import ToolRegistry
from harness.types import Message, Session, TokenUsage, ToolCall
from harness.types.context import ContextSnapshot
from harness.types.steer import PendingSteer

EventSink = Callable[[RuntimeEvent], None]
CompactionPreview = Callable[[list[Message], ContextSnapshot], ContextCompaction | None]


class ContextCountingUnavailable(RuntimeError):
    """The selected provider cannot measure or compact the current request."""
T = TypeVar("T")
DEFAULT_MAX_STEPS = 20
DEFAULT_MAX_RUN_SECONDS = 300.0


def _tool_call_details(calls: list[ToolCall]) -> str:
    return "\n".join(
        f"- {call.name} {json.dumps(call.arguments, sort_keys=True)}"
        for call in calls
    )


def _compaction_context(messages: list[Message]) -> tuple[int, Message | None]:
    """Recover the latest usable summary and the first unsummarized index."""
    for index in range(len(messages) - 1, -1, -1):
        notice = messages[index]
        if notice.stop_reason != "compaction_required" or notice.compaction_preview_status != "completed":
            continue
        text = notice.compaction_preview or ""
        match = re.match(r"Session context summary\nPrior conversation through message ([0-9]+)\.", text)
        if match is not None and (cut := int(match[1])) < index:
            return cut + 1, Message(role=RoleEnum.SYSTEM, content=text)
    return 0, None


def _model_history(messages: list[Message]) -> list[Message]:
    """Keep recorded tool results paired when an earlier run was interrupted."""
    history = [message.model_copy(deep=True) for message in messages]
    for index, message in enumerate(history):
        if message.role != RoleEnum.ASSISTANT or not message.tool_calls:
            continue
        completed = 0
        for result_index, call in enumerate(message.tool_calls, start=index + 1):
            if result_index >= len(history):
                break
            result = history[result_index]
            if result.role != RoleEnum.TOOL or result.name != call.name:
                break
            completed += 1
        if completed < len(message.tool_calls):
            unresolved = message.tool_calls[completed:]
            message.tool_calls = message.tool_calls[:completed]
            message.content = (
                f"{message.content}\n\n"
                "No result was recorded for these earlier tool calls. Their outcomes are unknown. "
                "Check the current state before retrying.\n"
                f"{_tool_call_details(unresolved)}"
            ).strip()
    return history


class AgentRuntime:
    """Engine that drives one bounded agent turn: model ↔ tools until a reply."""

    def __init__(
        self, model: ModelAdapter | None = None, registry: ToolRegistry | None = None, *,
        adapter: ModelAdapter | None = None,
        max_steps: int = DEFAULT_MAX_STEPS,
        max_run_seconds: float = DEFAULT_MAX_RUN_SECONDS,
        preview_compaction: CompactionPreview | None = None,
        selected_skills: list[tuple[str, str]] | None = None,
    ) -> None:
        model = adapter if adapter is not None else model
        if model is None or registry is None:
            raise TypeError("AgentRuntime requires a model adapter and tool registry")
        if isinstance(max_steps, bool) or not isinstance(max_steps, int) or max_steps < 1:
            raise ValueError("max_steps must be a positive integer")
        if (isinstance(max_run_seconds, bool)
                or not isinstance(max_run_seconds, (int, float))
                or not math.isfinite(max_run_seconds) or max_run_seconds <= 0):
            raise ValueError("max_run_seconds must be a positive finite number")
        self.max_steps = max_steps
        self.max_run_seconds = max_run_seconds
        self.preview_compaction = preview_compaction
        self.selected_skills = selected_skills or []
        self.adapter = model
        self.model = model
        capabilities = getattr(model, "capabilities", None)
        self._supports_context_preflight = getattr(capabilities, "prompt_estimation", False) is True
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

    def _model_input(self, messages: list[Message]) -> tuple[int, Message | None, list[Message], list[Message]]:
        """Build the model history, including selected skills in one system message.

        Each selected skill is formatted as ``User-selected skill (<name>)`` and
        concatenated with the other system context before being sent to the model.
        Returns the transcript start index, prior summary, raw tail, and final history.
        """
        # Isolate the transcript from late model completions/mutations.
        start, prior_summary = _compaction_context(messages)
        tail = _model_history(messages[start:])
        history = [message for message in tail if message.stop_reason != "compaction_required"]
        system_context = [prior_summary.content] if prior_summary is not None else []
        for name, instructions in self.selected_skills:
            system_context.append(f"User-selected skill ({name}) for this turn:\n{instructions}")
        if system_context:
            history.insert(0, Message(role=RoleEnum.SYSTEM, content="\n\n".join(system_context)))
        return start, prior_summary, tail, history

    def compact_session(
        self, session: Session, *, on_event: EventSink,
    ) -> tuple[ContextCompaction, ContextSnapshot, ContextSnapshot] | None:
        """Compact completed session history on demand without running the agent."""
        if not self._supports_context_preflight or self.preview_compaction is None:
            raise ContextCountingUnavailable("Session compaction is unavailable.")
        start, prior_summary, tail, history = self._model_input(session.messages)
        if not any(message.role == RoleEnum.USER for message in tail):
            return None

        snapshots: list[ContextSnapshot] = []
        self.adapter.preflight(history, snapshots.append)
        summary = self.preview_compaction([prior_summary, *tail] if prior_summary is not None else tail, snapshots[0])
        if summary is None:
            return None
        summary = self._transcript_summary(summary, start, prior_summary)
        notice = Message(
            role=RoleEnum.ASSISTANT, stop_reason="compaction_required",
            compaction_preview=summary.to_text(), compaction_preview_status="completed",
        )
        _, _, _, rebuilt = self._model_input([*session.messages, notice])
        self.adapter.preflight(rebuilt, snapshots.append)
        on_event(RuntimeEvent(type=SessionEventType.ASSISTANT_MESSAGE, data={
            "message_index": len(session.messages), "message": notice.model_dump(mode="json"),
        }))
        session.append_message(notice)
        after = snapshots[1]
        on_event(RuntimeEvent(type=SessionEventType.CONTEXT_UPDATED, data=after.model_dump(mode="json")))
        session.context = after
        return summary, snapshots[0], after

    @staticmethod
    def _transcript_summary(
        summary: ContextCompaction, start: int, prior_summary: Message | None,
    ) -> ContextCompaction:
        return summary.model_copy(update={
            "summarized_through_message_index": (
                summary.summarized_through_message_index + start - int(prior_summary is not None)
            ),
        })

    def advance(
        self, session: Session, *, on_event: EventSink | None = None,
        take_pending_steer: Callable[[], PendingSteer | None] | None = None,
    ) -> list[Message]:
        """Process one user turn by alternating model calls and tool results."""
        produced: list[Message] = []
        model_responses: list[Message] = []
        self.last_run_usage = None
        expires_at = time.monotonic() + self.max_run_seconds
        # Only this exception marks the run deadline. Providers can time out independently.
        deadline_error = TimeoutError("Agent run deadline exceeded")
        event_lock = threading.Lock()
        closed = False
        steps_used = 0
        response: Message | None = None
        pending: list[ToolCall] = []
        active_tool: ToolCall | None = None

        def check_deadline() -> None:
            if time.monotonic() >= expires_at:
                raise deadline_error

        def close_stream() -> None:
            nonlocal closed
            with event_lock:
                closed = True

        def run_operation(action: Callable[[], T]) -> T:
            # Keep timed-out workers tracked until they finish.
            result: Future[T] = Future()

            def run() -> None:
                if time.monotonic() >= expires_at:
                    return
                try:
                    result.set_result(action())
                except BaseException as exc:
                    result.set_exception(exc)

            check_deadline()
            worker = threading.Thread(target=run, daemon=True, name="harness-operation")
            self._workers.append(worker)
            worker.start()
            wait((result,), timeout=max(0, expires_at - time.monotonic()))
            check_deadline()
            return result.result()

        def emit(event_type: SessionEventType, data: dict) -> None:
            if on_event is not None:
                on_event(RuntimeEvent(type=event_type, data=data))

        def on_token(kind: str, delta: str) -> None:
            # Also abort cooperative providers (cloud adapters close their stream when this
            # raises). Suppress callbacks from late, uncooperative model responses.
            with event_lock:
                if closed or time.monotonic() >= expires_at:
                    raise TimeoutError("Agent token stream closed")
                if kind == "thinking":
                    emit(SessionEventType.THINKING, {"delta": delta})
                elif kind == "content":
                    emit(SessionEventType.ASSISTANT, {"delta": delta})

        def append(message: Message, *, final_response: bool = False) -> None:
            if message.role == RoleEnum.ASSISTANT:
                record = {
                    "message": message.model_dump(mode="json"),
                    "message_index": len(session.messages), "final_response": final_response,
                }
                if message.provider_continuation is not None:
                    record["provider_continuation"] = message.provider_continuation.model_dump(mode="json")
                emit(SessionEventType.ASSISTANT_MESSAGE, record)
            session.append_message(message)
            produced.append(message)

        def set_context(snapshot: ContextSnapshot) -> None:
            emit(SessionEventType.CONTEXT_UPDATED, snapshot.model_dump(mode="json"))
            session.context = snapshot
            session.touch()

        def measure(history: list[Message]) -> tuple[bool, ContextSnapshot | None]:
            measurements: list[ContextSnapshot] = []
            required = run_operation(lambda: self.adapter.preflight(history, measurements.append))
            if not measurements:
                return False, None
            snapshot = measurements[0]
            set_context(snapshot)
            return required, snapshot

        def compaction_notice(
            snapshot: ContextSnapshot, message: str, *, terminal: bool = True,
        ) -> Message:
            notice = Message(role=RoleEnum.ASSISTANT, content=message, stop_reason="compaction_required")
            append(notice)
            emit(SessionEventType.COMPACTION_REQUIRED, {
                **snapshot.model_dump(mode="json"), "message": message, "terminal": terminal,
            })
            return notice

        try:
            # Check the current history for compaction, then call the model.
            # A reply without tool calls ends the turn. With steps remaining,
            # save the proposal and append each tool result before the next check.
            # See learning.md at the repository root for the full turn pseudocode.
            for step in range(1, self.max_steps + 1):
                response = None
                start, prior_summary, tail, history = self._model_input(session.messages)
                measured_context = None
                if self._supports_context_preflight:
                    should_compact, measured_context = measure(history)
                    if should_compact and measured_context is not None:
                        preview = self.preview_compaction
                        notice = compaction_notice(
                            measured_context,
                            ("The estimated prompt and output reserve exceed the model context window."
                             if measured_context.count_source == "request_utf8_estimate"
                             else "Context compaction is required. History has been preserved."),
                            terminal=preview is None,
                        )
                        if preview is None:
                            break

                        emit(SessionEventType.COMPACTION_STARTED, {"model": measured_context.model})
                        try:
                            preview_history = [prior_summary, *tail] if prior_summary is not None else tail
                            summary = run_operation(lambda: preview(preview_history, measured_context))
                        except Exception as exc:
                            notice.compaction_preview = (
                                "Compaction preview exceeded the run deadline." if exc is deadline_error
                                else f"Could not generate a compaction preview: {exc}"
                            )
                            notice.compaction_preview_status = "failed"
                            emit(SessionEventType.COMPACTION_FAILED, {"message": notice.compaction_preview})
                            if exc is deadline_error:
                                raise
                            break

                        if summary is None:
                            notice.compaction_preview = "No complete conversation prefix fits the compaction budget."
                            notice.compaction_preview_status = "failed"
                            emit(SessionEventType.COMPACTION_FAILED, {"message": notice.compaction_preview})
                            break

                        # The compactor reports an index relative to its input. Save a
                        # transcript index so the next turn can reconstruct the same tail.
                        summary = self._transcript_summary(summary, start, prior_summary)
                        text = summary.to_text()
                        notice.compaction_preview = text
                        notice.compaction_preview_status = "completed"
                        emit(SessionEventType.MESSAGE_UPDATED, {
                            "message_index": len(session.messages) - 1, "message": notice.model_dump(mode="json"),
                        })
                        emit(SessionEventType.COMPACTION_COMPLETED, {
                            "summary": summary.model_dump(mode="json"),
                            "message": text,
                        })
                        _, _, _, history = self._model_input(session.messages)
                        still_requires_compaction, measured_context = measure(history)
                        if still_requires_compaction:
                            compaction_notice(
                                measured_context, "Paused: the compacted prompt still exceeds the context budget.",
                            )
                            break

                def generate() -> Message:
                    nonlocal steps_used
                    steps_used += 1
                    return self.model.generate(history, on_token=on_token)

                response = run_operation(generate)
                model_responses.append(response)
                if response.usage is not None:
                    session.add_usage(
                        input_tokens=response.usage.input_tokens or 0,
                        output_tokens=response.usage.output_tokens or 0,
                    )
                if measured_context is not None and measured_context.count_source == "request_utf8_estimate":
                    usage = response.usage
                    if usage is not None and usage.complete:
                        set_context(measured_context.model_copy(update={
                            "input_tokens": usage.input_tokens, "output_tokens": usage.output_tokens,
                            "measurement": "last_call", "count_source": "provider_reported_usage",
                            "reserved_output": 0,
                        }))
                elif measured_context is not None:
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
                pending = list(response.tool_calls)

                if not pending:
                    append(response, final_response=True)
                    break

                if step == self.max_steps:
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
                    emit(SessionEventType.BUDGET_EXHAUSTED, {
                        "reason": "max_steps", "steps_used": steps_used,
                        "max_steps": self.max_steps, "message": notice,
                        "skipped_tool_calls": [call.model_dump() for call in pending],
                    })
                    break

                append(response)
                while pending:
                    check_deadline()
                    active_tool = pending.pop(0)
                    call = active_tool
                    emit(SessionEventType.TOOL_CALL, {
                        "id": call.id, "name": call.name,
                        "arguments": call.arguments,
                    })
                    tool_result = run_operation(lambda: self.registry.execute(call))
                    content = (f"[{tool_result.error_code}] {tool_result.error}" if tool_result.error is not None
                               else str(tool_result.result))
                    tool_message = Message(role=RoleEnum.TOOL, content=content, name=call.name)
                    emit(SessionEventType.TOOL_RESULT, {
                        "tool_call_id": tool_result.tool_call_id, "name": call.name,
                        "result": tool_result.result, "error": tool_result.error,
                        "error_code": tool_result.error_code,
                        "message": tool_message.model_dump(mode="json"),
                        "message_index": len(session.messages),
                    })
                    append(tool_message)
                    active_tool = None

                if take_pending_steer is not None:
                    check_deadline()
                    steer = take_pending_steer()
                    if steer is not None:
                        message = Message(role=RoleEnum.USER, content=steer.content)
                        emit(SessionEventType.USER_MESSAGE, {
                            "source": "steer", "message": message.model_dump(mode="json"),
                            "steer_id": steer.steer_id,
                            "message_index": len(session.messages),
                        })
                        append(message)
        except TimeoutError as exc:
            if exc is not deadline_error:
                raise
            # Serialize the terminal event against any in-flight token callback.
            close_stream()
            skipped = list(pending)
            if response is not None and skipped:
                skipped_ids = {id(call) for call in skipped}
                response.tool_calls = [call for call in response.tool_calls
                                       if id(call) not in skipped_ids]
                response.skipped_tool_calls.extend(skipped)
                emit(SessionEventType.MESSAGE_UPDATED, {
                    "message": response.model_dump(mode="json"),
                    "message_index": next(i for i, m in enumerate(session.messages) if m is response),
                })
            if active_tool is not None:
                # This is an observation of uncertainty, not a claim of rollback.
                error = "Run deadline exceeded; tool result unavailable. Execution may still be finishing."
                tool_message = Message(role=RoleEnum.TOOL, name=active_tool.name,
                                       content=error, stop_reason="run_timeout")
                emit(SessionEventType.TOOL_RESULT, {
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
            emit(SessionEventType.RUN_TIMEOUT, {
                "reason": "max_run_seconds", "max_run_seconds": self.max_run_seconds,
                "steps_used": steps_used, "message": notice,
                "skipped_tool_calls": [call.model_dump() for call in skipped],
                "in_flight_tool_call": active_tool.model_dump() if active_tool else None,
            })
        finally:
            close_stream()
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
