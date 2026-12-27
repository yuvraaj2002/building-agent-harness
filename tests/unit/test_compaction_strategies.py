"""Compaction uses normal text generation without capability gates."""

import pytest

from harness.providers.model_metadata import ModelMetadata

from harness.enums import RoleEnum
from harness.memory.context_manager import ContextManager
from harness.types import Message, ToolCall


class TextOnlyModel:
    def __init__(self):
        self.calls = []

    def generate(self, messages, *, model=None, tools=True):
        self.calls.append((messages, model))
        return Message(role=RoleEnum.ASSISTANT, content="## What is left\nContinue the task.")


def history():
    return [Message(role=RoleEnum.USER, content="Fix src/parser.py"),
            Message(role=RoleEnum.ASSISTANT, content="Passed: pytest tests/test_parser.py")]


def test_text_only_model_needs_no_preflight_estimator_or_capabilities():
    model = TextOnlyModel()
    compactor = ContextManager(ModelMetadata(), summarizer=model, model="arbitrary-model")
    assert compactor.select_prefix(history(), input_budget=20_000) == 2
    assert model.calls == []
    summary = compactor.compact(history())
    assert summary.text.startswith("## What is left")
    assert summary.summarized_through_message_index == 1
    assert len(model.calls) == 1
    prompt = model.calls[0][0][0].content
    for literal in ["exact file paths", "commands that passed", "failing test names", "error snippets", "rejected approaches"]:
        assert literal in prompt


def tool_history():
    return [
        Message(role=RoleEnum.USER, content="Read src/parser.py"),
        Message(role=RoleEnum.ASSISTANT, tool_calls=[ToolCall(id="read", name="read_file", arguments={"path": "src/parser.py"})]),
        Message(role=RoleEnum.TOOL, name="read_file", content="START\n" + "verbose source\n" * 1000 + "\nEND: tests/test_parser.py::test_error failed"),
        Message(role=RoleEnum.ASSISTANT, content="The test still fails."),
    ]


def test_bulky_tool_outputs_are_excerpted_without_mutating_the_transcript():
    messages = tool_history()
    original = [message.model_dump() for message in messages]
    model = TextOnlyModel()
    compactor = ContextManager(ModelMetadata(), summarizer=model, model="any", max_tool_output_chars=256)
    assert compactor.select_prefix(messages, input_budget=20_000) == len(messages)
    compactor.compact(messages)
    prompt = model.calls[0][0][0].content
    assert "Tool output excerpt:" in prompt
    assert "characters omitted" in prompt
    assert "START" in prompt
    assert "tests/test_parser.py::test_error failed" in prompt
    assert len(prompt) < len(messages[2].content)
    assert [message.model_dump() for message in messages] == original


def test_tool_output_excerpting_can_be_disabled():
    messages = tool_history()
    model = TextOnlyModel()
    ContextManager(ModelMetadata(), summarizer=model, model="any", max_tool_output_chars=None).compact(messages)
    prompt = model.calls[0][0][0].content
    assert "Tool output excerpt:" not in prompt
    assert "verbose source\\n" * 1000 in prompt


def test_preview_leaves_cleanup_to_owner_on_failure():
    from harness.types.context import ContextSnapshot

    model = TextOnlyModel()
    model.provider = "custom-provider"
    model.metadata = ModelMetadata(context_window=20_000, max_output_tokens=1000)
    closed = []

    def fail(messages, *, model=None, tools=True):
        raise RuntimeError("summary generation failed")

    model.generate = fail
    model.close = lambda: closed.append(True)

    preview = ContextManager(ModelMetadata(), summarizer=model, model="arbitrary-id").preview
    snapshot = ContextSnapshot(
        model="arbitrary-id", context_window=20_000, requested_context_window=20_000,
        input_tokens=100, reserved_output=1000, threshold_tokens=15_200,
    )
    with pytest.raises(RuntimeError, match="summary generation failed"):
        preview(history(), snapshot)
    assert closed == []


def test_select_prefix_picks_mid_turn_completed_batch_boundary_without_splitting_batch():
    compactor = ContextManager(ModelMetadata(), max_tool_output_chars=None)
    messages = [
        Message(role=RoleEnum.USER, content="Inspect and update the project"),
        Message(role=RoleEnum.ASSISTANT, tool_calls=[ToolCall(id="c1", name="read_file", arguments={"path": "a.py"})]),
        Message(role=RoleEnum.TOOL, name="read_file", tool_call_id="c1", content="alpha"),
        Message(role=RoleEnum.ASSISTANT, tool_calls=[
            ToolCall(id="c2", name="read_file", arguments={"path": "b.py"}),
            ToolCall(id="c3", name="grep", arguments={"q": "foo"}),
        ]),
        Message(role=RoleEnum.TOOL, name="read_file", tool_call_id="c2", content="beta"),
        Message(role=RoleEnum.TOOL, name="grep", tool_call_id="c3", content="gamma" * 200),
    ]
    # Budget fits prefix through index 2 (User + first Assistant/Tool batch),
    # and is too small for the second batch ending at index 5.
    budget_for_first_batch = compactor._prompt_messages(messages[:3])[0].content
    cut = compactor.select_prefix(
        messages,
        input_budget=len(budget_for_first_batch),
        count_tokens=len,
    )
    assert cut == 3


def test_select_prefix_matches_out_of_order_multi_tool_batch_by_id_and_name():
    compactor = ContextManager(ModelMetadata(), max_tool_output_chars=None)
    by_id = [
        Message(role=RoleEnum.USER, content="Run checks"),
        Message(role=RoleEnum.ASSISTANT, tool_calls=[
            ToolCall(id="c1", name="read_file", arguments={"path": "a.py"}),
            ToolCall(id="c2", name="read_file", arguments={"path": "b.py"}),
        ]),
        Message(role=RoleEnum.TOOL, name="read_file", tool_call_id="c2", content="b"),
        Message(role=RoleEnum.TOOL, name="read_file", tool_call_id="c1", content="a"),
    ]
    assert compactor.select_prefix(by_id, input_budget=20_000) == 4

    by_name = [
        Message(role=RoleEnum.USER, content="Run checks"),
        Message(role=RoleEnum.ASSISTANT, tool_calls=[
            ToolCall(id="c1", name="read_file", arguments={"path": "a.py"}),
            ToolCall(id="c2", name="grep", arguments={"q": "x"}),
        ]),
        Message(role=RoleEnum.TOOL, name="grep", content="match"),
        Message(role=RoleEnum.TOOL, name="read_file", content="a"),
    ]
    assert compactor.select_prefix(by_name, input_budget=20_000) == 4


def test_select_prefix_never_cuts_incomplete_batch_or_orphaned_tool():
    compactor = ContextManager(ModelMetadata(), max_tool_output_chars=None)
    incomplete = [
        Message(role=RoleEnum.USER, content="Run two tools"),
        Message(role=RoleEnum.ASSISTANT, tool_calls=[
            ToolCall(id="c1", name="read_file", arguments={"path": "a.py"}),
            ToolCall(id="c2", name="grep", arguments={"q": "x"}),
        ]),
        Message(role=RoleEnum.TOOL, name="read_file", tool_call_id="c1", content="a"),
    ]
    assert compactor.select_prefix(incomplete, input_budget=20_000) == 0

    orphaned = [
        Message(role=RoleEnum.USER, content="Hello"),
        Message(role=RoleEnum.TOOL, name="read_file", tool_call_id="c1", content="orphan"),
    ]
    assert compactor.select_prefix(orphaned, input_budget=20_000) == 0
