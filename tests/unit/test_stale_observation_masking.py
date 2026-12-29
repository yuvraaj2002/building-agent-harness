from unittest.mock import Mock

import pytest

from harness.enums import RoleEnum
from harness.memory import context_config
from harness.memory.context_manager import ContextManager, mask_stale_tool_outputs
from harness.providers import ModelAdapter
from harness.providers.model_metadata import ModelMetadata
from harness.runtime import AgentRuntime
from harness.tools import ToolRegistry
from harness.types import Message, Session, ToolCall


def _large_output(prefix: str, lines: int = 10, width: int = 40) -> str:
    return "\n".join(f"{prefix}-line-{i:02d}: {'x' * width}" for i in range(lines))


def test_mask_stale_tool_outputs_respects_hot_tail_boundary() -> None:
    old_output = _large_output("old")
    recent_output = _large_output("recent")
    messages = [
        Message(role=RoleEnum.USER, content="start"),
        Message(
            role=RoleEnum.ASSISTANT,
            tool_calls=[ToolCall(id="c1", name="read_files", arguments={})],
        ),
        Message(role=RoleEnum.TOOL, name="read_files", tool_call_id="c1", content=old_output),
        Message(
            role=RoleEnum.ASSISTANT,
            tool_calls=[ToolCall(id="c2", name="search_files", arguments={})],
        ),
        Message(role=RoleEnum.TOOL, name="search_files", tool_call_id="c2", content=recent_output),
        Message(role=RoleEnum.ASSISTANT, content="done"),
    ]
    # len(messages) == 6; hot_tail_messages=3 -> protected_start == 3.
    # index 2 (old_output) is < 3 and < last_assistant_idx (5) -> masked.
    # index 4 (recent_output) is >= 3 -> preserved.
    masked = mask_stale_tool_outputs(messages, hot_tail_messages=3)

    assert len(masked) == len(messages)
    # Non-destructive: original messages remain untouched.
    assert messages[2].content == old_output
    assert masked[2] is not messages[2]
    assert masked[2].role == RoleEnum.TOOL
    assert masked[2].name == "read_files"
    assert masked[2].tool_call_id == "c1"
    assert masked[2].content == (
        f"[Stale tool output omitted: read_files "
        f"({len(old_output.splitlines())} lines, {len(old_output):,} chars)]"
    )
    assert masked[4].content == recent_output
    assert masked[0].content == "start"
    assert masked[1] is messages[1]
    assert masked[5].content == "done"

    # Boundary check: hot_tail_messages=4 -> protected_start == 2, so index 2 is protected.
    boundary = mask_stale_tool_outputs(messages, hot_tail_messages=4)
    assert boundary[2].content == old_output
    assert boundary[4].content == recent_output


def test_mask_stale_tool_outputs_never_masks_unconsumed_tool_results() -> None:
    consumed = _large_output("consumed")
    unconsumed = _large_output("unconsumed")
    messages = [
        Message(role=RoleEnum.USER, content="start"),
        Message(
            role=RoleEnum.ASSISTANT,
            tool_calls=[ToolCall(id="c1", name="read_files", arguments={})],
        ),
        Message(role=RoleEnum.TOOL, name="read_files", tool_call_id="c1", content=consumed),
        Message(
            role=RoleEnum.ASSISTANT,
            tool_calls=[ToolCall(id="c2", name="search_files", arguments={})],
        ),
        Message(role=RoleEnum.TOOL, name="search_files", tool_call_id="c2", content=unconsumed),
    ]
    # Even with hot_tail_messages=0, index 4 is after last_assistant_idx (3).
    masked = mask_stale_tool_outputs(messages, hot_tail_messages=0)

    assert masked[2].content.startswith("[Stale tool output omitted: read_files ")
    assert masked[4].content == unconsumed


def test_mask_stale_tool_outputs_returns_copy_when_no_assistant_message() -> None:
    messages = [
        Message(role=RoleEnum.USER, content="start"),
        Message(role=RoleEnum.TOOL, name="read_files", tool_call_id="c1", content=_large_output("raw")),
    ]
    masked = mask_stale_tool_outputs(messages, hot_tail_messages=0)
    assert masked == messages
    assert masked is not messages


def test_mask_stale_tool_outputs_skips_outputs_below_min_chars() -> None:
    short_output = "a" * (context_config.MIN_MASKABLE_TOOL_OUTPUT_CHARS - 1)
    exact_output = "b" * context_config.MIN_MASKABLE_TOOL_OUTPUT_CHARS
    messages = [
        Message(role=RoleEnum.USER, content="start"),
        Message(role=RoleEnum.ASSISTANT, tool_calls=[ToolCall(id="c1", name="t1", arguments={})]),
        Message(role=RoleEnum.TOOL, name="t1", tool_call_id="c1", content=short_output),
        Message(role=RoleEnum.TOOL, tool_call_id="c2", content=exact_output),
        Message(role=RoleEnum.ASSISTANT, content="done"),
    ]
    masked = mask_stale_tool_outputs(messages, hot_tail_messages=0)

    assert masked[2].content == short_output
    assert masked[3].content == (
        f"[Stale tool output omitted: tool "
        f"(1 lines, {len(exact_output):,} chars)]"
    )


def test_mask_stale_tool_outputs_preserves_offloaded_path() -> None:
    path = "/tmp/data/tool_outputs/call_1.txt"
    content = (
        f"{'h' * 120}\n"
        f"[Tool output excerpt: 5000 characters omitted (200 lines total); full output saved to: {path}   ]\n"
        f"{'t' * 120}"
    )
    messages = [
        Message(role=RoleEnum.USER, content="start"),
        Message(role=RoleEnum.ASSISTANT, tool_calls=[ToolCall(id="c1", name="read_files", arguments={})]),
        Message(role=RoleEnum.TOOL, name="read_files", tool_call_id="c1", content=content),
        Message(role=RoleEnum.ASSISTANT, content="done"),
    ]
    masked = mask_stale_tool_outputs(messages, hot_tail_messages=0)

    assert masked[2].content == (
        f"[Stale tool output omitted: read_files "
        f"(3 lines, {len(content):,} chars); "
        f"full output saved to: {path}]"
    )


def test_hot_tail_zero_masks_all_consumed_tool_outputs() -> None:
    out1 = _large_output("one")
    out2 = _large_output("two")
    messages = [
        Message(role=RoleEnum.USER, content="start"),
        Message(role=RoleEnum.ASSISTANT, tool_calls=[ToolCall(id="c1", name="t1", arguments={})]),
        Message(role=RoleEnum.TOOL, name="t1", tool_call_id="c1", content=out1),
        Message(role=RoleEnum.ASSISTANT, tool_calls=[ToolCall(id="c2", name="t2", arguments={})]),
        Message(role=RoleEnum.TOOL, name="t2", tool_call_id="c2", content=out2),
        Message(role=RoleEnum.ASSISTANT, content="final"),
    ]
    masked = mask_stale_tool_outputs(messages, hot_tail_messages=0)

    assert masked[2].content.startswith("[Stale tool output omitted: t1 ")
    assert masked[4].content.startswith("[Stale tool output omitted: t2 ")
    assert masked[5].content == "final"


@pytest.mark.parametrize("bad_value", [-1, -10, True, False, 1.5, "4", None])
def test_runtime_rejects_invalid_hot_tail_messages(bad_value) -> None:
    model = Mock(spec=ModelAdapter)
    with pytest.raises(ValueError, match="hot_tail_messages"):
        AgentRuntime(model=model, registry=ToolRegistry(), hot_tail_messages=bad_value)


def test_runtime_model_input_masks_history_without_mutating_session_or_tail() -> None:
    big_output = _large_output("payload", lines=60, width=60)
    session = Session(
        id="mask-runtime",
        messages=[
            Message(role=RoleEnum.USER, content="step 1"),
            Message(
                role=RoleEnum.ASSISTANT,
                tool_calls=[ToolCall(id="c1", name="read_files", arguments={})],
            ),
            Message(role=RoleEnum.TOOL, name="read_files", tool_call_id="c1", content=big_output),
            Message(role=RoleEnum.ASSISTANT, content="intermediate"),
            Message(role=RoleEnum.USER, content="step 2"),
            Message(role=RoleEnum.ASSISTANT, content="latest"),
        ],
    )
    model = Mock(spec=ModelAdapter)
    metadata = ModelMetadata(context_window=32_768, max_output_tokens=4_096)
    context_manager = ContextManager(metadata)

    runtime_masked = AgentRuntime(
        model=model,
        registry=ToolRegistry(),
        context_manager=context_manager,
        selected_skills=[("demo", "be concise")],
        hot_tail_messages=2,
    )
    runtime_unmasked = AgentRuntime(
        model=model,
        registry=ToolRegistry(),
        context_manager=context_manager,
        selected_skills=[("demo", "be concise")],
        hot_tail_messages=100,
    )

    _, _, tail, history = runtime_masked._model_input(session.messages)
    _, _, _, unmasked_history = runtime_unmasked._model_input(session.messages)

    # session.messages and tail remain completely unmasked.
    assert session.messages[2].content == big_output
    assert tail[2].content == big_output
    # system_context is inserted at index 0 after masking.
    assert history[0].role == RoleEnum.SYSTEM
    assert "User-selected skill (demo)" in history[0].content
    assert history[3].content.startswith("[Stale tool output omitted: read_files ")
    assert unmasked_history[3].content == big_output

    masked_snapshot = runtime_masked._measure_context(history, None, model="test-model")
    unmasked_snapshot = runtime_unmasked._measure_context(unmasked_history, None, model="test-model")
    assert masked_snapshot.input_tokens < unmasked_snapshot.input_tokens
