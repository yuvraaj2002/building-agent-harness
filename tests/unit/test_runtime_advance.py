from pathlib import Path

from harness.enums import RoleEnum
from unittest.mock import Mock

from harness.providers import Model
from harness.runtime import AgentRuntime
from harness.tools import build_default_registry
from harness.types import Message, Session, ToolCall

FIXTURE = Path(__file__).resolve().parents[2] / "fixtures" / "calculator"


def model_with_tool_reply():
    """Test-only responses; production always uses the Ollama adapter."""
    responses = iter([
        Message(role=RoleEnum.ASSISTANT, tool_calls=[
            ToolCall(id="call_1", name="list_files", arguments={"path": "."}),
        ]),
        Message(role=RoleEnum.ASSISTANT, content="The workspace includes calculator.py."),
    ])

    def generate(messages, *, on_token=None):
        response = next(responses)
        if response.content and on_token is not None:
            on_token("content", response.content)
        return response

    return Mock(spec=Model, generate=Mock(side_effect=generate))


def test_advance_runs_tool_call_then_final_assistant_reply() -> None:
    session = Session(
        id="test-session",
        messages=[Message(role=RoleEnum.USER, content="What files are here?")],
    )
    runtime = AgentRuntime(
        model=model_with_tool_reply(),
        registry=build_default_registry(workspace=FIXTURE),
    )
    events: list[str] = []

    produced = runtime.advance(
        session,
        on_event=lambda event: events.append(event.type),
    )

    assert len(produced) == 3
    assert [message.role for message in produced] == [
        RoleEnum.ASSISTANT,
        RoleEnum.TOOL,
        RoleEnum.ASSISTANT,
    ]

    first_assistant, tool_message, final_assistant = produced

    assert len(first_assistant.tool_calls) == 1
    tool_call = first_assistant.tool_calls[0]
    assert tool_call.id == "call_1"
    assert tool_call.name == "list_files"
    assert tool_call.arguments == {"path": "."}

    assert tool_message.name == "list_files"
    assert "calculator.py" in tool_message.content
    assert final_assistant.tool_calls == []
    assert "calculator.py" in final_assistant.content

    assert session.messages[0].role == RoleEnum.USER
    assert session.messages[1:] == produced
    # The response fixture streams a content delta, then runtime emits the final assistant marker.
    assert events == ["tool_call", "tool_result", "assistant", "assistant"]



def test_advance_stops_when_model_returns_no_tool_calls() -> None:
    session = Session(
        id="test-session",
        messages=[Message(role=RoleEnum.TOOL, content="already done")],
    )
    runtime = AgentRuntime(
        model=Mock(spec=Model, generate=Mock(return_value=Message(role=RoleEnum.ASSISTANT, content="already done"))),
        registry=build_default_registry(),
    )

    produced = runtime.advance(session)

    assert len(produced) == 1
    assert produced[0].role == RoleEnum.ASSISTANT
    assert produced[0].tool_calls == []
    assert "already done" in produced[0].content


def test_registry_execute_returns_tool_result_with_matching_id() -> None:
    registry = build_default_registry(workspace=FIXTURE)
    tool_call = ToolCall(id="call_9", name="list_files", arguments={"path": "."})

    tool_result = registry.execute(tool_call)

    assert tool_result.tool_call_id == "call_9"
    assert isinstance(tool_result.result, list)
    assert "calculator.py" in tool_result.result
    assert tool_result.error is None


def test_registry_execute_unknown_tool_sets_error() -> None:
    registry = build_default_registry(workspace=FIXTURE)
    tool_call = ToolCall(id="call_2", name="missing", arguments={})

    tool_result = registry.execute(tool_call)

    assert tool_result.tool_call_id == "call_2"
    assert tool_result.result is None
    assert tool_result.error == "unknown tool 'missing'"


def test_budget_stops_all_proposals_on_last_step_and_resets_next_turn() -> None:
    from harness.tools import ToolRegistry
    from harness.types import ToolSpec

    executed = []
    registry = ToolRegistry()
    registry.register(ToolSpec(name="record", description="record", parameters={},
                               handler=lambda value: (executed.append(value), "recorded")[1]))

    class RepeatingModel:
        calls = 0

        def generate(self, messages, *, on_token=None):
            self.calls += 1
            return Message(role=RoleEnum.ASSISTANT, tool_calls=[
                ToolCall(id=f"{self.calls}-{i}", name="record", arguments={"value": i})
                for i in range(2)
            ])

    model = RepeatingModel()
    runtime = AgentRuntime(model, registry, max_steps=2)
    session = Session(id="bounded", messages=[Message(role=RoleEnum.USER, content="go")])
    events = []
    runtime.advance(session, on_event=events.append)
    assert model.calls == 2
    assert executed == [0, 1]
    assert [e.type for e in events] == ["tool_call", "tool_result", "tool_call", "tool_result", "budget_exhausted"]
    stop = events[-1]
    assert stop.data["steps_used"] == stop.data["max_steps"] == 2
    assert len(stop.data["skipped_tool_calls"]) == 2
    proposal = session.messages[-2]
    assert proposal.tool_calls == []
    assert len(proposal.skipped_tool_calls) == 2
    assert proposal.stop_reason == "budget_exhausted"
    assert "not executed" in session.messages[-1].content
    session.append_message(Message(role=RoleEnum.USER, content="continue"))
    runtime.advance(session)
    assert model.calls == 4
    assert executed == [0, 1, 0, 1]


def test_final_answer_on_last_step_succeeds() -> None:
    runtime = AgentRuntime(model_with_tool_reply(), build_default_registry(workspace=FIXTURE), max_steps=2)
    session = Session(id="final", messages=[Message(role=RoleEnum.USER, content="files?")])
    events = []
    runtime.advance(session, on_event=events.append)
    assert session.messages[-1].tool_calls == []
    assert session.messages[-1].stop_reason is None
    assert "budget_exhausted" not in [e.type for e in events]


def test_runtime_rejects_invalid_step_limits() -> None:
    import pytest

    for limit in (0, -1, True, 1.5):
        with pytest.raises(ValueError, match="positive integer"):
            AgentRuntime(model_with_tool_reply(), build_default_registry(), max_steps=limit)


def test_deadline_returns_while_model_is_blocked_and_discards_late_tokens() -> None:
    import threading
    import time

    release = threading.Event()

    class BlockedModel:
        def generate(self, messages, *, on_token=None):
            release.wait(2)
            if on_token:
                on_token("content", "late answer")
            return Message(role=RoleEnum.ASSISTANT, content="late answer")

    runtime = AgentRuntime(BlockedModel(), build_default_registry(), max_run_seconds=0.03)
    session = Session(id="blocked", messages=[Message(role=RoleEnum.USER, content="go")])
    events = []
    try:
        started = time.monotonic()
        runtime.advance(session, on_event=events.append)
        assert time.monotonic() - started < 1
        assert [event.type for event in events] == ["run_timeout"]
        assert not runtime.is_idle()
        assert session.messages[-1].stop_reason == "run_timeout"
        assert "late answer" not in session.messages[-1].content
    finally:
        release.set()
        runtime.wait_for_idle()
    assert [event.type for event in events] == ["run_timeout"]
    assert runtime.is_idle()


def test_deadline_covers_tools_and_records_unstarted_batch_members() -> None:
    import threading
    from harness.tools import ToolRegistry
    from harness.types import ToolSpec

    release = threading.Event()
    executed = []

    def slow_tool(value):
        executed.append(value)
        release.wait(2)
        return "finished"

    class BatchModel:
        calls = 0

        def generate(self, messages, *, on_token=None):
            self.calls += 1
            return Message(role=RoleEnum.ASSISTANT, tool_calls=[
                ToolCall(id=str(i), name="slow", arguments={"value": i})
                for i in range(3)
            ])

    registry = ToolRegistry()
    registry.register(ToolSpec(name="slow", description="slow", parameters={}, handler=slow_tool))
    model = BatchModel()
    runtime = AgentRuntime(model, registry, max_run_seconds=0.1)
    session = Session(id="slow", messages=[Message(role=RoleEnum.USER, content="go")])
    events = []
    try:
        runtime.advance(session, on_event=events.append)
        assert executed == [0]
        assert model.calls == 1
        assert session.messages[1].tool_calls[0].id == "0"
        assert [c.id for c in session.messages[1].skipped_tool_calls] == ["1", "2"]
        assert len(session.messages[1].tool_calls) == 1
        assert session.messages[-2].stop_reason == "run_timeout"
        assert events[-1].type == "run_timeout"
        assert events[-1].data["in_flight_tool_call"]["id"] == "0"
        assert events[-2].data["status"] == "outcome_unknown"
    finally:
        release.set()
        runtime.wait_for_idle()
    assert executed == [0]
    assert "finished" not in [m.content for m in session.messages]


def test_deadline_is_shared_across_model_and_tools(monkeypatch) -> None:
    from types import SimpleNamespace
    from harness.tools import ToolRegistry
    from harness.types import ToolSpec

    clock = [100.0]
    monkeypatch.setattr("harness.runtime.time", SimpleNamespace(monotonic=lambda: clock[0]))

    class Model:
        calls = 0

        def generate(self, messages, *, on_token=None):
            self.calls += 1
            clock[0] += 0.6
            return Message(role=RoleEnum.ASSISTANT, tool_calls=[
                ToolCall(id="one", name="consume_time", arguments={})
            ])

    def consume_time():
        clock[0] += 0.6
        return "result after overall deadline"

    model = Model()
    registry = ToolRegistry()
    registry.register(ToolSpec(name="consume_time", description="clock", parameters={}, handler=consume_time))
    runtime = AgentRuntime(model, registry, max_run_seconds=1)
    session = Session(id="cumulative", messages=[Message(role=RoleEnum.USER, content="go")])
    runtime.advance(session)
    runtime.wait_for_idle()
    assert model.calls == 1
    assert session.messages[-1].stop_reason == "run_timeout"


def test_runtime_rejects_invalid_run_deadlines() -> None:
    import pytest

    for value in (0, -1, True, "2", float("inf"), float("nan")):
        with pytest.raises(ValueError, match="positive finite"):
            AgentRuntime(model_with_tool_reply(), build_default_registry(), max_run_seconds=value)
