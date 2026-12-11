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
