import pytest

from harness.memory.context import ContextWindow
from harness.runtime import AgentRuntime
from harness.enums import RoleEnum
from harness.types import Message, Session, TokenUsage, ToolCall, ToolSpec
from harness.tools import ToolRegistry


@pytest.mark.parametrize("count,required,reason", [
    (23756, False, None),
    (23757, True, "occupancy_threshold"),
    (26624, True, "occupancy_threshold"),
    (27853, True, "occupancy_threshold"),
    (40000, True, "occupancy_threshold"),
])
def test_32k_threshold_and_output_reserve(count, required, reason):
    snapshot = ContextWindow.evaluate_budget(model="test", input_tokens=count, context_window=32768)
    assert snapshot.context_window == 32768
    assert snapshot.threshold_tokens == 27853
    assert snapshot.max_input_tokens == 23756
    assert snapshot.compaction_required == required
    assert snapshot.reason == reason


def test_smaller_active_allocation_wins_over_requested_window():
    snapshot = ContextWindow.evaluate_budget(model="test", input_tokens=100, context_window=4096)
    assert snapshot.context_window == 4096
    assert snapshot.requested_context_window == 32768
    assert snapshot.compaction_required


def test_preflight_pauses_without_generation_or_tools_and_preserves_history():
    class Model:
        def generate(self, *args, **kwargs):
            pytest.fail("Oversized context must never reach generation")

    user = Message(role=RoleEnum.USER, content="long input")
    session = Session(id="s", messages=[user])
    events = []
    runtime = AgentRuntime(Model(), ToolRegistry(), preflight=lambda messages: ContextWindow.evaluate_budget(
        model="test", input_tokens=27853, context_window=32768,
    ))
    runtime.advance(session, on_event=events.append)
    assert session.messages[0] == user
    assert session.messages[-1].stop_reason == "compaction_required"
    assert [e.type for e in events] == ["context_updated", "assistant_message", "compaction_required"]
    assert session.input_tokens == 0


def test_rechecks_large_tool_results_before_next_model_call():
    model_calls = []
    counts = iter([10, 30000])
    histories = []
    executed = []
    class Model:
        def generate(self, messages, *, on_token=None):
            model_calls.append(True)
            return Message(role=RoleEnum.ASSISTANT, tool_calls=[
                ToolCall(id="a", name="read", arguments={}),
                ToolCall(id="b", name="read", arguments={}),
            ], usage=TokenUsage(input_tokens=10, output_tokens=2))

    def preflight(messages):
        histories.append(messages)
        return ContextWindow.evaluate_budget(model="test", input_tokens=next(counts), context_window=32768)

    registry = ToolRegistry()
    registry.register(ToolSpec(name="read", description="read", parameters={}, handler=lambda: (executed.append(True), "x" * 20000)[1]))
    session = Session(id="s", messages=[Message(role=RoleEnum.USER, content="read")])
    events = []
    AgentRuntime(Model(), registry, preflight=preflight).advance(session, on_event=events.append)
    assert len(model_calls) == 1
    assert len(executed) == 2
    assert [m.role for m in histories[1]] == [RoleEnum.USER, RoleEnum.ASSISTANT, RoleEnum.TOOL, RoleEnum.TOOL]
    assert len(histories[1][-1].content) == 20000
    assert session.context.used_tokens == 30000
    assert events[-1].type == "compaction_required"


def test_cumulative_usage_is_not_context_occupancy():
    class Model:
        def generate(self, messages, *, on_token=None):
            return Message(role=RoleEnum.ASSISTANT, content="ok", usage=TokenUsage(input_tokens=20, output_tokens=2))
    session = Session(id="s", input_tokens=1_000_000, messages=[Message(role=RoleEnum.USER, content="hello")])
    events = []
    AgentRuntime(Model(), ToolRegistry(), preflight=lambda messages: ContextWindow.evaluate_budget(
        model="test", input_tokens=20, context_window=32768,
    )).advance(session, on_event=events.append)
    assert session.input_tokens == 1_000_020
    assert session.context.used_tokens == 22
    assert not any(e.type == "compaction_required" for e in events)


def test_count_mismatch_stops_tools_and_preserves_unexecuted_proposal():
    class Model:
        def generate(self, messages, *, on_token=None):
            return Message(role=RoleEnum.ASSISTANT, tool_calls=[ToolCall(id="a", name="act", arguments={})],
                           usage=TokenUsage(input_tokens=11, output_tokens=2))
    registry = ToolRegistry()
    registry.register(ToolSpec(name="act", description="act", parameters={}, handler=lambda: pytest.fail("tool executed")))
    session = Session(id="s")
    with pytest.raises(RuntimeError, match="counts disagree"):
        AgentRuntime(Model(), registry, preflight=lambda messages: ContextWindow.evaluate_budget(
            model="test", input_tokens=10, context_window=32768,
        )).advance(session)
    assert session.messages[-1].tool_calls == []
    assert session.messages[-1].skipped_tool_calls[0].id == "a"


def test_context_snapshot_survives_sqlite_restart(tmp_path):
    from harness.api.store import SessionStore
    path = tmp_path / "sessions.db"
    store = SessionStore(path)
    session = store.create()
    session.context = ContextWindow.evaluate_budget(model="test", input_tokens=30000, context_window=32768)
    store.save(session)
    store.close()
    reopened = SessionStore(path)
    try:
        assert reopened.get(session.id).context == session.context
    finally:
        reopened.close()


def test_output_threshold_pauses_only_after_complete_tool_batch():
    executed = []
    class Model:
        def generate(self, messages, *, on_token=None):
            return Message(role=RoleEnum.ASSISTANT, tool_calls=[
                ToolCall(id="a", name="read", arguments={}),
                ToolCall(id="b", name="read", arguments={}),
            ], usage=TokenUsage(input_tokens=23700, output_tokens=100))
    registry = ToolRegistry()
    registry.register(ToolSpec(name="read", description="read", parameters={}, handler=lambda: (executed.append(True), "ok")[1]))
    session = Session(id="s")
    events = []
    AgentRuntime(Model(), registry, preflight=lambda messages: ContextWindow.evaluate_budget(
        model="test", input_tokens=23700, context_window=32768,
    )).advance(session, on_event=events.append)
    assert executed == [True, True]
    assert session.context.used_tokens == 23800
    assert events[-1].type == "compaction_required"
    assert events[-1].data["reason"] == "occupancy_threshold"
    assert sum(e.type == "tool_result" for e in events) == 2
    assert [m.role for m in session.messages] == [RoleEnum.ASSISTANT, RoleEnum.TOOL, RoleEnum.TOOL, RoleEnum.ASSISTANT]


def test_compaction_event_is_not_hidden_by_simultaneous_step_limit():
    class Model:
        def generate(self, messages, *, on_token=None):
            return Message(role=RoleEnum.ASSISTANT, tool_calls=[ToolCall(id="a", name="act", arguments={})],
                           usage=TokenUsage(input_tokens=23700, output_tokens=100))
    session = Session(id="s")
    events = []
    AgentRuntime(Model(), ToolRegistry(), max_steps=1, preflight=lambda messages: ContextWindow.evaluate_budget(
        model="test", input_tokens=23700, context_window=32768,
    )).advance(session, on_event=events.append)
    assert any(e.type == "budget_exhausted" for e in events)
    assert events[-1].type == "compaction_required"
    assert not any(e.type == "tool_call" for e in events)
