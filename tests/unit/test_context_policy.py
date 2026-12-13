from types import SimpleNamespace

import pytest

from harness.memory import context_config
from harness.types.context import ContextSnapshot

from harness.memory.context_compaction import ContextCompaction
from harness.memory.context_management import ContextWindow
from harness.runtime import AgentRuntime
from harness.enums import RoleEnum
from harness.types import Message, Session, TokenUsage, ToolCall, ToolSpec
from harness.tools import ToolRegistry


def preflight_with_count(count):
    def preflight(messages, on_context):
        snapshot = ContextSnapshot(model="test", input_tokens=count, context_window=32768, threshold_tokens=26215)
        required = count >= snapshot.threshold_tokens
        on_context(snapshot.model_copy(update={
            "compaction_required": required,
            "reason": "occupancy_threshold" if required else None,
        }))
        return required

    return preflight


def check_rendered_count(monkeypatch, count, window, required):
    def encode(rendered, *, add_special_tokens):
        assert rendered == "full rendered prompt" and add_special_tokens
        return SimpleNamespace(ids=range(count))

    tokenizer = SimpleNamespace(encode=encode)
    monkeypatch.setattr(ContextWindow, "_liquid_tokenizer", staticmethod(lambda: tokenizer))
    snapshots = []
    assert ContextWindow.should_compact(
        model=context_config.LIQUID_MODEL, digest=context_config.LIQUID_DIGEST,
        rendered="full rendered prompt", context_window=window, on_context=snapshots.append,
    ) is required
    return snapshots[0]


@pytest.mark.parametrize("count,required,reason", [
    (1000, False, None),
    (26214, False, None),
    (26215, True, "occupancy_threshold"),
    (40000, True, "occupancy_threshold"),
])
def test_32k_input_threshold(monkeypatch, count, required, reason):
    snapshot = check_rendered_count(monkeypatch, count, 32768, required)
    assert snapshot.context_window == 32768
    assert snapshot.threshold_tokens == 26215
    assert snapshot.max_input_tokens == 26214
    assert snapshot.reserved_output == 0
    assert snapshot.compaction_required == required
    assert snapshot.reason == reason


@pytest.mark.parametrize("count,required", [(3200, False), (3201, True)])
def test_smaller_active_allocation_wins_over_requested_window(monkeypatch, count, required):
    snapshot = check_rendered_count(monkeypatch, count, 4000, required)
    assert snapshot.context_window == 4000
    assert snapshot.requested_context_window == 32768
    assert snapshot.compaction_required == required


def test_preflight_pauses_without_generation_or_tools_and_preserves_history():
    class Model:
        def generate(self, *args, **kwargs):
            pytest.fail("Oversized context must never reach generation")

    user = Message(role=RoleEnum.USER, content="long input")
    session = Session(id="s", messages=[user])
    events = []
    runtime = AgentRuntime(Model(), ToolRegistry(), preflight=preflight_with_count(26215))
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

    def preflight(messages, on_context):
        histories.append(messages)
        return preflight_with_count(next(counts))(messages, on_context)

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


def test_compaction_resumes_after_tool_results_without_replaying_tools():
    older = [
        Message(role=RoleEnum.USER, content="Earlier task"),
        Message(role=RoleEnum.ASSISTANT, content="Earlier answer"),
    ]
    session = Session(id="s", messages=[*older, Message(role=RoleEnum.USER, content="Read the file")])
    counts = iter([10, 30000, 100])
    checked = []
    calls = []
    executed = []

    def preflight(messages, on_context):
        checked.append(messages)
        return preflight_with_count(next(counts))(messages, on_context)

    def compact(messages, snapshot):
        assert [message.content for message in messages[:2]] == ["Earlier task", "Earlier answer"]
        assert snapshot.input_tokens == 30000
        return ContextCompaction(summarized_through_message_index=1, current_objective="Earlier task")

    class Model:
        def generate(self, messages, *, on_token=None):
            assert messages == checked[-1]
            calls.append(messages)
            if len(calls) == 1:
                return Message(
                    role=RoleEnum.ASSISTANT, tool_calls=[ToolCall(id="read", name="read", arguments={})],
                    usage=TokenUsage(input_tokens=10, output_tokens=2),
                )
            assert messages[0].role == RoleEnum.SYSTEM
            assert "Earlier task" in messages[0].content
            assert [message.role for message in messages[1:]] == [RoleEnum.USER, RoleEnum.ASSISTANT, RoleEnum.TOOL]
            assert messages[-1].content == "file contents"
            return Message(
                role=RoleEnum.ASSISTANT, content="File read", usage=TokenUsage(input_tokens=100, output_tokens=2),
            )

    def read():
        executed.append("read")
        return "file contents"

    registry = ToolRegistry()
    registry.register(ToolSpec(name="read", description="read", parameters={}, handler=read))
    runtime = AgentRuntime(Model(), registry, preflight=preflight, preview_compaction=compact, max_steps=2)
    runtime.advance(session)

    assert executed == ["read"]
    assert len(calls) == 2
    assert session.messages[:2] == older
    assert session.messages[-1].content == "File read"
    assert runtime.last_run_usage.input_tokens == 110


def test_cumulative_usage_is_not_context_occupancy():
    class Model:
        def generate(self, messages, *, on_token=None):
            return Message(role=RoleEnum.ASSISTANT, content="ok", usage=TokenUsage(input_tokens=20, output_tokens=2))
    session = Session(id="s", input_tokens=1_000_000, messages=[Message(role=RoleEnum.USER, content="hello")])
    events = []
    AgentRuntime(Model(), ToolRegistry(), preflight=preflight_with_count(20)).advance(session, on_event=events.append)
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
        AgentRuntime(Model(), registry, preflight=preflight_with_count(10)).advance(session)
    assert session.messages[-1].tool_calls == []
    assert session.messages[-1].skipped_tool_calls[0].id == "a"


def test_context_snapshot_survives_jsonl_restart(tmp_path):
    from harness.api.store import SessionStore
    from harness.session_events.transcript import TranscriptStore

    transcripts = TranscriptStore(tmp_path)
    store = SessionStore(transcripts)
    session = store.create()
    session.context = ContextSnapshot(model="test", input_tokens=30000, context_window=32768, threshold_tokens=26215)
    store.save(session)
    assert SessionStore(transcripts).get(session.id).context == session.context


def test_last_call_output_does_not_trigger_compaction():
    class Model:
        def generate(self, messages, *, on_token=None):
            return Message(role=RoleEnum.ASSISTANT, content="ok",
                           usage=TokenUsage(input_tokens=26200, output_tokens=100))

    session = Session(id="s")
    events = []
    AgentRuntime(Model(), ToolRegistry(), preflight=preflight_with_count(26200)).advance(session, on_event=events.append)
    assert session.context.used_tokens == 26300
    assert not session.context.compaction_required
    assert not any(e.type == "compaction_required" for e in events)


def test_step_limit_does_not_trigger_post_generation_compaction():
    class Model:
        def generate(self, messages, *, on_token=None):
            return Message(role=RoleEnum.ASSISTANT, tool_calls=[ToolCall(id="a", name="act", arguments={})],
                           usage=TokenUsage(input_tokens=26200, output_tokens=100))
    session = Session(id="s")
    events = []
    AgentRuntime(Model(), ToolRegistry(), max_steps=1, preflight=preflight_with_count(26200)).advance(session, on_event=events.append)
    assert any(e.type == "budget_exhausted" for e in events)
    assert events[-1].type == "budget_exhausted"
    assert not any(e.type in {"tool_call", "compaction_required"} for e in events)
