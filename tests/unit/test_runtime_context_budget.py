"""Integration checks for local occupancy decisions and bounded reactive recovery."""

from dataclasses import replace

import pytest

from harness.enums import RoleEnum
from harness.memory.context_manager import ContextManager, estimate_delta_tokens
from harness.memory.context_compaction import ContextCompaction
from harness.providers import PromptEstimate
from harness.providers.errors import ContextLengthExceeded
from harness.providers.model_metadata import ModelMetadata
from harness.runtime import AgentRuntime
from harness.tools import ToolRegistry
from harness.types import Message, Session, TokenUsage, ToolCall, ToolSpec


class Adapter:
    provider = "fixture"
    model = "model"
    metadata = ModelMetadata(context_window=10_000, max_output_tokens=1000)

    def __init__(self, responses, *, full_input=100, exact_input=100):
        self.responses = iter(responses)
        self.histories = []
        self.full_input = full_input
        self.exact_input = exact_input
        self.count_calls = 0

    def estimate_prompt(self, messages, *, model=None):
        return PromptEstimate(model or self.model, self.full_input, self.metadata.context_window, self.metadata.max_output_tokens)

    def count_tokens(self, messages, *, model=None):
        self.count_calls += 1
        return self.exact_input

    def preflight(self, *args, **kwargs):
        raise AssertionError("Mandatory provider preflight must not run")

    def generate(self, messages, *, on_token=None, model=None):
        self.histories.append(list(messages))
        response = next(self.responses)
        if isinstance(response, Exception):
            raise response
        return response


def manager_with_preview(adapter, preview):
    manager = ContextManager(adapter.metadata, summarizer=adapter)
    manager.preview = preview
    return manager


def reply(text="Done", *, input_tokens=1000, output_tokens=100):
    return Message(
        role=RoleEnum.ASSISTANT, provider="fixture", model="model", content=text,
        usage=TokenUsage(input_tokens=input_tokens, output_tokens=output_tokens),
    )


def new_session():
    return Session(id="context", provider="fixture", model="model", messages=[
        Message(role=RoleEnum.USER, content="First turn"),
    ])


def test_usage_baseline_survives_runtime_recreation_and_ignores_billing_total():
    adapter = Adapter([reply(), reply(input_tokens=1200)])
    session = new_session()
    session.input_tokens = 1_000_000
    events = []
    AgentRuntime(adapter=adapter, context_manager=ContextManager(adapter.metadata), registry=ToolRegistry()).advance(session)
    assert session.context.last_turn_total_tokens == 1100

    addition = Message(role=RoleEnum.USER, content="Continue with the next task")
    session.append_message(addition)
    AgentRuntime(adapter=adapter, context_manager=ContextManager(adapter.metadata), registry=ToolRegistry()).advance(session, on_event=events.append)
    estimates = [event.data for event in events if event.type == "context_updated" and event.data["measurement"] == "preflight"]
    assert estimates[0]["input_tokens"] == 1100 + estimate_delta_tokens([addition])
    assert len(adapter.histories) == 2
    assert session.input_tokens == 1_002_200
    assert adapter.count_calls == 0


def test_large_tool_result_is_budgeted_before_following_model_call():
    registry = ToolRegistry()
    registry.register(ToolSpec("verbose", "Read verbose output", {"type": "object"}, lambda: "x" * 35_000))
    proposal = reply()
    proposal.tool_calls = [ToolCall(id="verbose-1", name="verbose", arguments={})]
    adapter = Adapter([proposal])
    session = new_session()
    events = []
    AgentRuntime(
        adapter=adapter,
        context_manager=ContextManager(adapter.metadata),
        registry=registry,
        max_tool_output_chars=None,
    ).advance(session, on_event=events.append)

    assert len(adapter.histories) == 1
    estimates = [event.data for event in events if event.type == "context_updated" and event.data["measurement"] == "preflight"]
    assert estimates[-1]["input_tokens"] >= 11_100
    assert estimates[-1]["compaction_required"]
    assert session.messages[-1].stop_reason == "compaction_required"


@pytest.mark.parametrize("advertised,local_input,expected_calls", [
    (False, 7200, 0),
    (True, 5000, 0),
    (True, 7200, 1),
    (True, 8500, 0),
])
def test_exact_count_is_optional_and_only_near_threshold(advertised, local_input, expected_calls):
    adapter = Adapter([reply()], full_input=local_input, exact_input=6000)
    adapter.metadata = replace(adapter.metadata, supports_token_count_api=advertised)
    AgentRuntime(adapter=adapter, context_manager=ContextManager(adapter.metadata), registry=ToolRegistry()).advance(new_session())
    assert adapter.count_calls == expected_calls


def recoverable_history():
    return [Message(role=RoleEnum.USER, content="Older task"), reply("Older result"),
            Message(role=RoleEnum.USER, content="Current task")]


def test_context_rejection_compacts_once_retries_and_keeps_current_user_message():
    adapter = Adapter([ContextLengthExceeded("too large"), reply("Recovered")])
    session = Session(id="retry", provider="fixture", model="model", messages=recoverable_history())
    compactions = []

    def compact(messages, context):
        compactions.append(messages)
        return ContextCompaction(summarized_through_message_index=1, text="## What is done\nOlder task done.")

    produced = AgentRuntime(adapter=adapter, context_manager=manager_with_preview(adapter, compact), registry=ToolRegistry()).advance(session)
    assert len(compactions) == 1
    assert len(adapter.histories) == 2
    assert produced[-1].content == "Recovered"
    assert any("Older task done." in message.content for message in adapter.histories[1])
    assert any(message.role == RoleEnum.USER and message.content == "Current task" for message in adapter.histories[1])


def test_second_context_rejection_does_not_loop_or_compact_again():
    adapter = Adapter([ContextLengthExceeded("first"), ContextLengthExceeded("second")])
    session = Session(id="retry-twice", provider="fixture", model="model", messages=recoverable_history())
    compactions = []

    def compact(messages, context):
        compactions.append(messages)
        return ContextCompaction(summarized_through_message_index=1, text="Older task done.")

    with pytest.raises(ContextLengthExceeded, match="second"):
        AgentRuntime(adapter=adapter, context_manager=manager_with_preview(adapter, compact), registry=ToolRegistry()).advance(session)
    assert len(compactions) == 1
    assert len(adapter.histories) == 2


def test_other_provider_errors_do_not_trigger_compaction_or_retry():
    adapter = Adapter([RuntimeError("provider rejected authentication")])
    session = Session(id="auth", provider="fixture", model="model", messages=recoverable_history())
    compactions = []
    with pytest.raises(RuntimeError, match="authentication"):
        AgentRuntime(adapter=adapter, context_manager=manager_with_preview(adapter, lambda *args: compactions.append(args)), registry=ToolRegistry()).advance(session)
    assert compactions == []
    assert len(adapter.histories) == 1


def test_oversized_compaction_candidate_is_not_activated_and_prior_summary_remains():
    older = recoverable_history()[:2]
    prior_text = ContextCompaction(
        summarized_through_message_index=1, text="Earlier confirmed state.",
    ).to_text()
    prior_notice = Message(
        role=RoleEnum.ASSISTANT, stop_reason="compaction_required",
        compaction_preview=prior_text, compaction_preview_status="completed",
    )
    current = Message(role=RoleEnum.USER, content="Current task remains pending")
    original = [*older, prior_notice, current]
    session = Session(id="failed-candidate", provider="fixture", model="model", messages=list(original))
    adapter = Adapter([], full_input=8000)

    def compact(messages, context):
        return ContextCompaction(summarized_through_message_index=0, text="OVERSIZED " * 10_000)

    runtime = AgentRuntime(adapter=adapter, context_manager=manager_with_preview(adapter, compact), registry=ToolRegistry())
    runtime.advance(session)

    assert adapter.histories == []
    assert session.messages[:len(original)] == original
    assert session.messages[-1].compaction_preview_status == "failed"
    _, recovered_summary, _, active_history = runtime._model_input(session.messages)
    assert recovered_summary.content == prior_text
    assert any(message.content == current.content for message in active_history)
    assert not any("OVERSIZED" in message.content for message in active_history)


@pytest.mark.parametrize("error", [NotImplementedError("unsupported"), RuntimeError("service unavailable")])
def test_optional_exact_count_failure_falls_back_to_local_estimate(error):
    adapter = Adapter([reply()], full_input=6800)
    adapter.metadata = replace(adapter.metadata, supports_token_count_api=True)

    def fail_count(messages, *, model=None):
        adapter.count_calls += 1
        raise error

    adapter.count_tokens = fail_count
    session = new_session()
    events = []
    AgentRuntime(adapter=adapter, context_manager=ContextManager(adapter.metadata), registry=ToolRegistry()).advance(session, on_event=events.append)

    assert adapter.count_calls == 1
    assert len(adapter.histories) == 1
    assert session.messages[-1].content == "Done"
    preflight = next(event.data for event in events if event.type == "context_updated")
    assert preflight["input_tokens"] == 6800
    assert not preflight["compaction_required"]


@pytest.mark.parametrize("usage", [None, TokenUsage(input_tokens=1000, output_tokens=None)])
def test_missing_or_partial_usage_does_not_block_tool_execution(usage):
    executed = []
    registry = ToolRegistry()
    registry.register(ToolSpec(
        "echo", "Echo", {"type": "object"}, lambda: executed.append("echo") or "echo result",
    ))
    proposal = reply()
    proposal.usage = usage
    proposal.tool_calls = [ToolCall(id="echo-1", name="echo", arguments={})]
    adapter = Adapter([proposal, reply("Completed")])
    session = new_session()

    AgentRuntime(adapter=adapter, context_manager=ContextManager(adapter.metadata), registry=registry).advance(session)

    assert executed == ["echo"]
    assert len(adapter.histories) == 2
    assert any(message.role == RoleEnum.TOOL and message.content == "echo result" for message in session.messages)
    assert session.messages[-1].content == "Completed"


def test_compact_session_supports_mid_turn_prefix_and_assistant_tool_tail():
    adapter = Adapter([], full_input=100)
    messages = [
        Message(role=RoleEnum.USER, content="Inspect and fix"),
        Message(role=RoleEnum.ASSISTANT, tool_calls=[ToolCall(id="c1", name="read_file", arguments={})]),
        Message(role=RoleEnum.TOOL, name="read_file", tool_call_id="c1", content="first"),
        Message(role=RoleEnum.ASSISTANT, tool_calls=[ToolCall(id="c2", name="write_file", arguments={})]),
        Message(role=RoleEnum.TOOL, name="write_file", tool_call_id="c2", content="second"),
    ]
    session = Session(id="mid-turn", provider="fixture", model="model", messages=messages)

    compactions = []

    def compact(preview_messages, context):
        compactions.append(preview_messages)
        # First compaction summarizes through index 2 (first Assistant/Tool batch);
        # second compaction summarizes through Tool(c2) (index 2 in preview_messages, index 4 in session.messages).
        cut_index = 2
        return ContextCompaction(summarized_through_message_index=cut_index, text="## What is done\nCompacted.")

    runtime = AgentRuntime(adapter=adapter, context_manager=manager_with_preview(adapter, compact), registry=ToolRegistry())
    events = []
    first = runtime.compact_session(session, on_event=events.append)
    assert first is not None
    assert first[0].summarized_through_message_index == 2

    start, prior_summary, tail, history = runtime._model_input(session.messages)
    assert start == 3
    assert prior_summary is not None
    assert tail[0].role == RoleEnum.ASSISTANT
    assert tail[0].tool_calls[0].id == "c2"
    assert [m.role for m in history] == [RoleEnum.SYSTEM, RoleEnum.ASSISTANT, RoleEnum.TOOL]

    # A follow-up compaction on the Assistant(tool_calls)-led tail also succeeds without a User message in tail.
    second = runtime.compact_session(session, on_event=events.append)
    assert second is not None
    assert second[0].summarized_through_message_index == 4


def test_compact_session_preserves_raw_tail_with_context_manager():
    class SummaryAdapter(Adapter):
        def generate(self, messages, *, on_token=None, model=None, tools=True):
            return Message(role=RoleEnum.ASSISTANT, content="## What is done\nEarlier turns summarized.")

    metadata = ModelMetadata(context_window=6_000, max_output_tokens=1_000)
    # input_budget = 5000, tail_budget = floor(5000 * 0.20) = 1000, threshold = 4000.
    adapter = SummaryAdapter([], full_input=100)
    adapter.metadata = metadata
    manager = ContextManager(metadata, summarizer=adapter, model="model", tail_ratio=0.20)

    messages = [
        Message(role=RoleEnum.USER, content="Turn 1 " + "a" * 2_000),
        Message(role=RoleEnum.ASSISTANT, content="Reply 1 " + "b" * 2_000),
        Message(role=RoleEnum.USER, content="Turn 2 " + "c" * 2_000),
        Message(role=RoleEnum.ASSISTANT, content="Reply 2 " + "d" * 2_000),
    ]
    # messages[2:] is ~4050 chars (~1160 tokens >= 1000 tail_budget), so cut == 2.
    session = Session(id="tail-preserve", provider="fixture", model="model", messages=messages)
    runtime = AgentRuntime(adapter=adapter, context_manager=manager, registry=ToolRegistry())

    events = []
    result = runtime.compact_session(session, on_event=events.append)
    assert result is not None
    summary, _, _ = result
    assert summary.summarized_through_message_index == 1

    start, prior_summary, tail, history = runtime._model_input(session.messages)
    assert start == 2
    assert prior_summary is not None
    assert "Earlier turns summarized." in prior_summary.content
    assert [m.content for m in tail if m.stop_reason != "compaction_required"] == [
        messages[2].content,
        messages[3].content,
    ]
    assert history[0].role == RoleEnum.SYSTEM
    assert [m.content for m in history[1:]] == [messages[2].content, messages[3].content]
