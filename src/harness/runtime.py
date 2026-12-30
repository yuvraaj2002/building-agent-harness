import hashlib
import json
import math
import re
import threading
import time
from collections.abc import Callable, Collection
from concurrent.futures import Future, wait
from pathlib import Path
from typing import Any, Literal, TypeVar

from harness.enums import RoleEnum
from harness.memory import context_config
from harness.memory.context_manager import (
    ContextManager,
    cap_tool_output,
    estimate_delta_tokens,
    mask_stale_tool_outputs,
)
from harness.memory.context_compaction import ContextCompaction
from harness.prompts import SYSTEM_PROMPT
from harness.providers.errors import ContextLengthExceeded
from harness.providers.model_adapter import ModelAdapter
from harness.session_events.events import RuntimeEvent, SessionEventType
from harness.tools import ToolRegistry
from harness.types import Message, Session, TokenUsage, ToolCall, ToolResult
from harness.types.context import ContextSnapshot
from harness.types.steer import PendingSteer

EventSink = Callable[[RuntimeEvent], None]
ToolApprovalDecision = Literal["approved", "denied", "expired", "cancelled"]


class ContextCountingUnavailable(RuntimeError):
    """The selected provider cannot measure or compact the current request."""
T = TypeVar("T")
DEFAULT_MAX_STEPS = 20
DEFAULT_MAX_RUN_SECONDS = 300.0
_SAFE_TOOL_CALL_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,127}")


def _safe_tool_output_filename(tool_call_id: str) -> str:
    """Return a safe filename for an offloaded tool output."""
    if _SAFE_TOOL_CALL_ID.fullmatch(tool_call_id):
        return f"{tool_call_id}.txt"
    stem = re.sub(r"[^A-Za-z0-9_-]+", "_", tool_call_id).strip("_") or "tool_output"
    suffix = hashlib.sha256(tool_call_id.encode("utf-8", errors="replace")).hexdigest()[:8]
    return f"{stem[:48]}_{suffix}.txt"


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
            if result.role != RoleEnum.TOOL or (
                result.tool_call_id != call.id if result.tool_call_id is not None else result.name != call.name
            ):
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
        selected_skills: list[tuple[str, str]] | None = None,
        available_skills: Collection[tuple[str, str, str]] = (),
        omitted_skills_count: int = 0,
        context_manager: ContextManager | None = None,
        max_tool_output_chars: int | None = context_config.MAX_TOOL_OUTPUT_CHARS,
        tool_output_dir: Path | str | None = None,
        hot_tail_messages: int = context_config.HOT_TAIL_MESSAGES,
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
        if (max_tool_output_chars is not None
                and (isinstance(max_tool_output_chars, bool)
                     or not isinstance(max_tool_output_chars, int)
                     or max_tool_output_chars < 1)):
            raise ValueError("max_tool_output_chars must be a positive integer or None")
        if isinstance(hot_tail_messages, bool) or not isinstance(hot_tail_messages, int) or hot_tail_messages < 0:
            raise ValueError("hot_tail_messages must be a non-negative integer")
        if (isinstance(omitted_skills_count, bool)
                or not isinstance(omitted_skills_count, int)
                or omitted_skills_count < 0):
            raise ValueError("omitted_skills_count must be a non-negative integer")
        self.max_steps = max_steps
        self.max_run_seconds = max_run_seconds
        self.max_tool_output_chars = max_tool_output_chars
        self.hot_tail_messages = hot_tail_messages
        self.tool_output_dir = Path(tool_output_dir) if tool_output_dir is not None else None
        self.preview_compaction = (context_manager.preview
                                   if context_manager is not None and context_manager.summarizer is not None else None)
        self.selected_skills = selected_skills or []
        self.available_skills = list(available_skills)
        self.omitted_skills_count = omitted_skills_count
        self.adapter = model
        self.model = model
        self.context_manager = context_manager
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
        history = mask_stale_tool_outputs(history, hot_tail_messages=self.hot_tail_messages)
        system_context = [prior_summary.content] if prior_summary is not None else []
        for name, instructions in self.selected_skills:
            system_context.append(f"User-selected skill ({name}) for this turn:\n{instructions}")
        if self.available_skills:
            catalog_lines = [
                "<available_skills>",
                "The following skills are available. When a skill matches the user's request, "
                "call load_skill(name=...) to load its instructions before proceeding.",
            ]
            for name, description, scope in self.available_skills:
                catalog_lines.append(f"- {name} ({scope}): {description}")
            if self.omitted_skills_count > 0:
                catalog_lines.append(
                    f"...and {self.omitted_skills_count} more skills omitted due to catalog budget. "
                    "Call search_skills(query=...) to find additional skills by keyword."
                )
            catalog_lines.append("</available_skills>")
            system_context.append("\n".join(catalog_lines))
        if system_context:
            history.insert(0, Message(role=RoleEnum.SYSTEM, content="\n\n".join(system_context)))
        return start, prior_summary, tail, history

    def _context_signature(self) -> str:
        """Invalidate a usage anchor when any non-history request input changes."""
        return json.dumps({
            "provider": getattr(self.adapter, "provider", None),
            "model": getattr(self.adapter, "model", None),
            "base_url": getattr(self.adapter, "base_url", None),
            "thinking": getattr(self.adapter, "think", None),
            "system": SYSTEM_PROMPT, "skills": self.selected_skills,
            "available_skills": self.available_skills,
            "omitted_skills_count": self.omitted_skills_count,
            "tools": [{"name": spec.name, "description": spec.description, "parameters": spec.parameters}
                      for spec in self.registry.specs()],
        }, ensure_ascii=False, separators=(",", ":"), sort_keys=True)

    def _measure_context(
        self, history: list[Message], previous: ContextSnapshot | None, *, model: str,
    ) -> ContextSnapshot:
        budget = self.context_manager
        if budget is None:
            raise ContextCountingUnavailable("Context metadata is unavailable.")
        signature = self._context_signature()

        def full_estimate() -> int:
            estimator = getattr(self.adapter, "estimate_prompt", None)
            if callable(estimator):
                # Concrete adapters implement this locally, without a provider API.
                return estimator(history).input_tokens
            return estimate_delta_tokens(history) + math.ceil(len(signature) / 3.5)

        snapshot = budget.estimate(
            history, model=model, previous=previous, request_signature=signature, full_estimate=full_estimate,
        )
        counter = getattr(self.adapter, "count_tokens", None)
        if (budget.metadata.supports_token_count_api and callable(counter)
                and budget.near_limit(snapshot.input_tokens)):
            try:
                counted = counter(history, model=model)
                if type(counted) is int and counted >= 0:
                    snapshot = budget.snapshot(counted, model=model, source="provider_exact_count")
            except Exception:
                # An optional count service must not make ordinary generation unavailable.
                pass
        return snapshot

    def compact_session(
        self, session: Session, *, on_event: EventSink,
    ) -> tuple[ContextCompaction, ContextSnapshot, ContextSnapshot] | None:
        """Compact completed session history on demand without running the agent."""
        if self.context_manager is None or self.preview_compaction is None:
            raise ContextCountingUnavailable("Session compaction is unavailable.")
        start, prior_summary, tail, history = self._model_input(session.messages)
        if not any(
            message.role in (RoleEnum.USER, RoleEnum.ASSISTANT) and message.stop_reason != "compaction_required"
            for message in tail
        ):
            return None

        model_id = session.model or getattr(self.adapter, "model", "unknown")
        before = self._measure_context(history, session.context, model=model_id)
        summary = self.preview_compaction([prior_summary, *tail] if prior_summary is not None else tail, before)
        if summary is None:
            return None
        summary = self._transcript_summary(summary, start, prior_summary)
        notice = Message(
            role=RoleEnum.ASSISTANT, stop_reason="compaction_required",
            compaction_preview=summary.to_text(), compaction_preview_status="completed",
        )
        _, _, _, rebuilt = self._model_input([*session.messages, notice])
        after = self._measure_context(rebuilt, None, model=model_id)
        if after.compaction_required:
            raise RuntimeError("The compacted prompt still exceeds the context budget; history was preserved.")
        on_event(RuntimeEvent(type=SessionEventType.ASSISTANT_MESSAGE, data={
            "message_index": len(session.messages), "message": notice.model_dump(mode="json"),
        }))
        session.append_message(notice)
        on_event(RuntimeEvent(type=SessionEventType.CONTEXT_UPDATED, data=after.model_dump(mode="json")))
        session.context = after
        return summary, before, after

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
        approve_tool: Callable[[ToolCall, float], ToolApprovalDecision] | None = None,
    ) -> list[Message]:
        """Process one user turn by alternating model calls and tool results.

        Approval callbacks run synchronously and must honor the absolute monotonic
        deadline passed as their second argument.
        """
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
        context_retried = False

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

        def append_tool_result(
            call: ToolCall, *, result: object = None, error: str | None = None,
            error_code: str | None = None,
        ) -> None:
            content = f"[{error_code}] {error}" if error is not None else str(result)
            offloaded_path: str | None = None
            if self.max_tool_output_chars is not None and len(content) > self.max_tool_output_chars:
                if self.tool_output_dir is not None:
                    self.tool_output_dir.mkdir(parents=True, exist_ok=True)
                    target = self.tool_output_dir / _safe_tool_output_filename(call.id)
                    target.write_text(content, encoding="utf-8")
                    offloaded_path = str(target)
                content = cap_tool_output(
                    content, self.max_tool_output_chars, offloaded_path=offloaded_path,
                )
            tool_message = Message(role=RoleEnum.TOOL, content=content, name=call.name, tool_call_id=call.id)
            event_data: dict[str, Any] = {
                "tool_call_id": call.id, "name": call.name,
                "result": result, "error": error, "error_code": error_code,
                "message": tool_message.model_dump(mode="json"),
                "message_index": len(session.messages),
            }
            if offloaded_path is not None:
                event_data["offloaded_path"] = offloaded_path
            emit(SessionEventType.TOOL_RESULT, event_data)
            append(tool_message)

        def approve_and_execute(
            call: ToolCall, approve: Callable[[ToolCall, float], ToolApprovalDecision],
        ) -> ToolResult | None:
            nonlocal active_tool
            dispatch_lock = threading.Lock()
            dispatched = False

            def mark_dispatched() -> None:
                nonlocal dispatched
                # The timeout path observes this boundary under the same lock.
                with dispatch_lock:
                    check_deadline()
                    dispatched = True

            try:
                check_deadline()
                decision = approve(call, expires_at)
                if decision == "approved":
                    return run_operation(lambda: self.registry.execute(call, before_invoke=mark_dispatched))
                if decision == "expired":
                    raise deadline_error
            except TimeoutError as exc:
                if exc is deadline_error:
                    with dispatch_lock:
                        if dispatched:
                            active_tool = call
                    if active_tool is None:
                        append_tool_result(call, error_code="approval_expired",
                                           error="Tool approval expired before execution.")
                raise

            if decision == "denied":
                append_tool_result(call, error_code="approval_denied", error="Tool approval was denied.")
            else:
                # Cancellation (or an invalid decision) does not authorize execution.
                append_tool_result(call, error_code="approval_cancelled", error="Tool approval was cancelled.")
            return None

        def set_context(snapshot: ContextSnapshot) -> None:
            emit(SessionEventType.CONTEXT_UPDATED, snapshot.model_dump(mode="json"))
            session.context = snapshot
            session.touch()

        def measure(history: list[Message], *, fresh: bool = False) -> tuple[bool, ContextSnapshot]:
            snapshot = run_operation(lambda: self._measure_context(
                history, None if fresh else session.context,
                model=session.model or getattr(self.adapter, "model", "unknown"),
            ))
            set_context(snapshot)
            return snapshot.compaction_required, snapshot

        def compaction_notice(
            snapshot: ContextSnapshot, message: str, *, terminal: bool = True,
        ) -> Message:
            notice = Message(role=RoleEnum.ASSISTANT, content=message, stop_reason="compaction_required")
            append(notice)
            emit(SessionEventType.COMPACTION_REQUIRED, {
                **snapshot.model_dump(mode="json"), "message": message, "terminal": terminal,
            })
            return notice

        def compact(snapshot: ContextSnapshot) -> bool:
            """Compact once, persist only a fitting candidate, and preserve the raw log."""
            preview = self.preview_compaction
            start, prior_summary, tail, _ = self._model_input(session.messages)
            notice = compaction_notice(
                snapshot, "Context compaction is required. History has been preserved.", terminal=preview is None,
            )
            if preview is None:
                return False
            emit(SessionEventType.COMPACTION_STARTED, {"model": snapshot.model})
            try:
                preview_history = [prior_summary, *tail] if prior_summary is not None else tail
                summary = run_operation(lambda: preview(preview_history, snapshot))
                if summary is None:
                    raise RuntimeError("No complete conversation prefix fits the compaction budget.")
                summary = self._transcript_summary(summary, start, prior_summary)
                candidate = notice.model_copy(update={
                    "compaction_preview": summary.to_text(), "compaction_preview_status": "completed",
                })
                _, _, _, rebuilt = self._model_input([*session.messages[:-1], candidate])
                after = run_operation(lambda: self._measure_context(rebuilt, None, model=snapshot.model))
                if after.compaction_required:
                    raise RuntimeError("The compacted prompt still exceeds the context budget.")
            except Exception as exc:
                notice.compaction_preview = (
                    "Compaction preview exceeded the run deadline." if exc is deadline_error
                    else f"Could not compact context: {exc}"
                )
                notice.compaction_preview_status = "failed"
                emit(SessionEventType.MESSAGE_UPDATED, {
                    "message_index": len(session.messages) - 1, "message": notice.model_dump(mode="json"),
                })
                emit(SessionEventType.COMPACTION_FAILED, {"message": notice.compaction_preview})
                if exc is deadline_error:
                    raise
                return False
            notice.compaction_preview = candidate.compaction_preview
            notice.compaction_preview_status = "completed"
            emit(SessionEventType.MESSAGE_UPDATED, {
                "message_index": len(session.messages) - 1, "message": notice.model_dump(mode="json"),
            })
            emit(SessionEventType.COMPACTION_COMPLETED, {
                "summary": summary.model_dump(mode="json"), "message": summary.to_text(),
            })
            set_context(after)
            return True

        try:
            # Count each logical model/tool step once; the context-rejection retry
            # shares its deadline and step, and cannot re-execute completed tools.
            for step in range(1, self.max_steps + 1):
                response = None
                _, _, _, history = self._model_input(session.messages)
                measured_context = None
                if self.context_manager is not None:
                    should_compact, measured_context = measure(history)
                    if should_compact:
                        if not compact(measured_context):
                            break
                        _, _, _, history = self._model_input(session.messages)
                        measured_context = session.context

                def generate() -> Message:
                    return self.model.generate(history, on_token=on_token)

                steps_used += 1
                try:
                    response = run_operation(generate)
                except ContextLengthExceeded:
                    if context_retried or measured_context is None or self.preview_compaction is None:
                        raise
                    context_retried = True
                    if not compact(measured_context):
                        break
                    _, _, _, history = self._model_input(session.messages)
                    measured_context = session.context
                    response = run_operation(generate)
                model_responses.append(response)
                if response.usage is not None:
                    # Billing totals deliberately remain cumulative and separate.
                    session.add_usage(
                        input_tokens=response.usage.input_tokens or 0,
                        output_tokens=response.usage.output_tokens or 0,
                    )
                if self.context_manager is not None and response.usage is not None and response.usage.complete:
                    set_context(self.context_manager.record(
                        [*history, response], response.usage,
                        model=session.model or getattr(self.adapter, "model", "unknown"),
                        request_signature=self._context_signature(),
                    ))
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
                    call = pending.pop(0)
                    emit(SessionEventType.TOOL_CALL, {
                        "id": call.id, "name": call.name,
                        "arguments": call.arguments,
                    })
                    if approve_tool is not None and self.registry.is_registered(call.name):
                        tool_result = approve_and_execute(call, approve_tool)
                        if tool_result is None:
                            continue
                    else:
                        active_tool = call
                        tool_result = run_operation(lambda: self.registry.execute(call))
                    append_tool_result(call, result=tool_result.result, error=tool_result.error,
                                       error_code=tool_result.error_code)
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
                tool_message = Message(role=RoleEnum.TOOL, name=active_tool.name, tool_call_id=active_tool.id,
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
