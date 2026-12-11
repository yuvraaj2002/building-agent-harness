import json

import httpx
import pytest

from harness.enums import RoleEnum
from harness.memory.context_compaction import ContextCompaction, ContextCompactor
from harness.providers import OllamaModel
from harness.tools import ToolRegistry
from harness.types import Message, ToolCall


@pytest.mark.parametrize(("budget", "tool_result_name", "expected_cut", "rendered_sizes"), [
    (10, "read", 7, [7]),
    (2, "read", 2, [7, 2]),
    (1, "read", 0, [7, 2]),
    (10, "wrong_tool", 2, [2]),
])
def test_select_prefix_checks_rendered_budget_at_complete_turn_boundaries(
    budget, tool_result_name, expected_cut, rendered_sizes,
):
    messages = [
        Message(role=RoleEnum.USER, content="First task"),
        Message(role=RoleEnum.ASSISTANT, content="First answer"),
        Message(role=RoleEnum.USER, content="Read two files"),
        Message(role=RoleEnum.ASSISTANT, tool_calls=[
            ToolCall(id="first", name="read", arguments={}),
            ToolCall(id="second", name="read", arguments={}),
        ]),
        Message(role=RoleEnum.TOOL, name="read", content="First result"),
        Message(role=RoleEnum.TOOL, name=tool_result_name, content="Second result"),
        Message(role=RoleEnum.ASSISTANT, content="Files read"),
        Message(role=RoleEnum.USER, content="Keep this turn verbatim"),
    ]
    sizes = []

    def render(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        assert body["model"] == "qwen3:4b"
        assert body["format"] == ContextCompaction.model_json_schema()
        assert body["_debug_render_only"] and not body["stream"]
        transcript = json.loads(body["messages"][1]["content"].split("Transcript prefix:\n", 1)[1])
        sizes.append(len(transcript))
        return httpx.Response(200, json={"_debug_info": {"rendered_template": f"rendered:{len(transcript)}"}})

    with httpx.Client(transport=httpx.MockTransport(render)) as client:
        engine = OllamaModel(ToolRegistry(), client=client)
        compactor = ContextCompactor(engine, model="qwen3:4b")
        cut = compactor.select_prefix(
            messages, input_budget=budget,
            count_tokens=lambda rendered: int(rendered.removeprefix("rendered:")),
        )

    assert cut == expected_cut
    assert sizes == rendered_sizes
    assert messages[cut].role == RoleEnum.USER


@pytest.mark.parametrize("has_all_results", [False, True])
def test_select_prefix_can_use_first_completed_tool_batch(has_all_results):
    from unittest.mock import Mock

    messages = [
        Message(role=RoleEnum.USER, content="List two directories"),
        Message(role=RoleEnum.ASSISTANT, tool_calls=[
            ToolCall(id="first", name="list_files", arguments={}),
            ToolCall(id="second", name="list_files", arguments={}),
        ]),
        Message(role=RoleEnum.TOOL, name="list_files", content="First result"),
    ]
    if has_all_results:
        messages.append(Message(role=RoleEnum.TOOL, name="list_files", content="Second result"))

    engine = Mock(spec=OllamaModel)
    engine.render_prompt.return_value = "rendered"
    cut = ContextCompactor(engine, model="test").select_prefix(
        messages, input_budget=100, count_tokens=len,
    )

    assert cut == (len(messages) if has_all_results else 0)
    assert engine.render_prompt.call_count == int(has_all_results)
    if has_all_results:
        assert "Second result" in engine.request_body.call_args.args[0][0].content
