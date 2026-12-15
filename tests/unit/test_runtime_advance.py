from pathlib import Path

from harness.enums import RoleEnum
from unittest.mock import Mock

from harness.providers import Model
from harness.runtime import AgentRuntime
from harness.tools import build_default_registry
from harness.types import Message, Session, ToolCall


def model_with_tool_reply():
    """Test-only responses; production uses a configured cloud adapter."""
    responses = iter([
        Message(role=RoleEnum.ASSISTANT, tool_calls=[
            ToolCall(id="call_1", name="list_files", arguments={"path": "."}),
        ]),
        Message(role=RoleEnum.ASSISTANT, content="The workspace includes main.py."),
    ])

    def generate(messages, *, on_token=None):
        response = next(responses)
        if response.content and on_token is not None:
            on_token("content", response.content)
        return response

    return Mock(spec=Model, generate=Mock(side_effect=generate))


def test_advance_runs_tool_call_then_final_assistant_reply(sample_workspace: Path) -> None:
    session = Session(
        id="test-session",
        messages=[Message(role=RoleEnum.USER, content="What files are here?")],
    )
    runtime = AgentRuntime(
        model=model_with_tool_reply(),
        registry=build_default_registry(workspace=sample_workspace),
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
    assert "main.py" in tool_message.content
    assert final_assistant.tool_calls == []
    assert "main.py" in final_assistant.content

    assert session.messages[0].role == RoleEnum.USER
    assert session.messages[1:] == produced
    # Full assistant messages surround tool execution; content deltas remain separate events.
    assert events == ["assistant_message", "tool_call", "tool_result", "assistant", "assistant_message"]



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


def test_registry_execute_returns_tool_result_with_matching_id(sample_workspace: Path) -> None:
    registry = build_default_registry(workspace=sample_workspace)
    tool_call = ToolCall(id="call_9", name="list_files", arguments={"path": "."})

    tool_result = registry.execute(tool_call)

    assert tool_result.tool_call_id == "call_9"
    assert isinstance(tool_result.result, dict)
    assert "main.py" in tool_result.result["entries"]
    assert tool_result.error is None


def test_registry_execute_unknown_tool_sets_error(sample_workspace: Path) -> None:
    registry = build_default_registry(workspace=sample_workspace)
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
    assert [e.type for e in events] == ["assistant_message", "tool_call", "tool_result", "tool_call", "tool_result", "assistant_message", "assistant_message", "budget_exhausted"]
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


def test_final_answer_on_last_step_succeeds(sample_workspace: Path) -> None:
    runtime = AgentRuntime(model_with_tool_reply(), build_default_registry(workspace=sample_workspace), max_steps=2)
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
        assert [event.type for event in events] == ["assistant_message", "run_timeout"]
        assert not runtime.is_idle()
        assert session.messages[-1].stop_reason == "run_timeout"
        assert "late answer" not in session.messages[-1].content
    finally:
        release.set()
        runtime.wait_for_idle()
    assert [event.type for event in events] == ["assistant_message", "run_timeout"]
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
        assert next(e for e in events if e.type == "tool_result").data["status"] == "outcome_unknown"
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


def test_usage_sums_model_steps_and_resets_for_each_turn(sample_workspace: Path) -> None:
    from harness.types import TokenUsage

    model = Mock(spec=Model, generate=Mock(side_effect=[
        Message(role=RoleEnum.ASSISTANT, tool_calls=[ToolCall(id="one", name="list_files", arguments={"path": "."})],
                usage=TokenUsage(input_tokens=100, output_tokens=10)),
        Message(role=RoleEnum.ASSISTANT, content="Done", usage=TokenUsage(input_tokens=140, output_tokens=20)),
        Message(role=RoleEnum.ASSISTANT, content="Next turn", usage=TokenUsage(input_tokens=30, output_tokens=5)),
    ]))
    session = Session(id="usage", messages=[Message(role=RoleEnum.USER, content="files")], input_tokens=5, output_tokens=6)
    runtime = AgentRuntime(model, build_default_registry(workspace=sample_workspace))
    runtime.advance(session)
    first_summary = session.messages[-1].run_usage
    assert first_summary.input_tokens == 240
    assert first_summary.output_tokens == 30
    assert first_summary.total_tokens == 270
    assert first_summary.complete
    assert session.input_tokens == 245
    assert session.output_tokens == 36
    session.append_message(Message(role=RoleEnum.USER, content="next"))
    runtime.advance(session)
    assert runtime.last_run_usage.total_tokens == 35
    assert first_summary.total_tokens == 270
    assert session.input_tokens == 275
    assert session.output_tokens == 41


def test_budget_stop_includes_usage_of_unexecuted_tool_proposal() -> None:
    from harness.types import TokenUsage

    model = Mock(spec=Model, generate=Mock(return_value=Message(
        role=RoleEnum.ASSISTANT, tool_calls=[ToolCall(id="one", name="list_files", arguments={"path": "."})],
        usage=TokenUsage(input_tokens=20, output_tokens=6),
    )))
    session = Session(id="budget-usage", messages=[Message(role=RoleEnum.USER, content="go")])
    runtime = AgentRuntime(model, build_default_registry(), max_steps=1)
    runtime.advance(session)
    assert session.messages[-1].stop_reason == "budget_exhausted"
    assert session.messages[-1].run_usage.total_tokens == 26
    assert session.messages[-1].run_usage.complete
    assert not any(message.role == RoleEnum.TOOL for message in session.messages)


def test_unreported_model_usage_makes_turn_partial(sample_workspace: Path) -> None:
    from harness.types import TokenUsage

    model = Mock(spec=Model, generate=Mock(side_effect=[
        Message(role=RoleEnum.ASSISTANT, tool_calls=[ToolCall(id="one", name="list_files", arguments={"path": "."})],
                usage=TokenUsage(input_tokens=10, output_tokens=2)),
        Message(role=RoleEnum.ASSISTANT, content="Usage not reported"),
    ]))
    session = Session(id="partial", messages=[Message(role=RoleEnum.USER, content="go")])
    runtime = AgentRuntime(model, build_default_registry(workspace=sample_workspace))
    runtime.advance(session)
    assert runtime.last_run_usage.total_tokens == 12
    assert runtime.last_run_usage.partial
    assert not runtime.last_run_usage.complete
