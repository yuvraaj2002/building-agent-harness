import json
from pathlib import Path

import httpx
import pytest
from pydantic import ValidationError

from harness.enums import RoleEnum
from harness.memory.context_compaction import ContextCompaction
from harness.prompts import SYSTEM_PROMPT
from harness.prompts.context_compaction_prompt import CONTEXT_COMPACTION_SYSTEM_PROMPT
from harness.providers.ollama_model import (
    OllamaModel,
    messages_to_ollama,
    response_to_message,
    tool_specs_to_ollama,
)
from harness.tools import build_default_registry
from harness.types import Message, ToolCall, ToolSpec

FIXTURE = Path(__file__).resolve().parents[2] / "fixtures" / "calculator"


def test_tool_specs_to_ollama_shape() -> None:
    specs = [
        ToolSpec(
            name="list_files",
            description="List files.",
            parameters={"type": "object", "properties": {}},
            handler=lambda: [],
        )
    ]

    tools = tool_specs_to_ollama(specs)

    assert tools == [
        {
            "type": "function",
            "function": {
                "name": "list_files",
                "description": "List files.",
                "parameters": {"type": "object", "properties": {}},
            },
        }
    ]


def test_messages_to_ollama_prepends_system_and_maps_roles() -> None:
    messages = [
        Message(role=RoleEnum.USER, content="What files are here?"),
        Message(
            role=RoleEnum.ASSISTANT,
            content="",
            tool_calls=[ToolCall(id="call_0", name="list_files", arguments={"path": "."})],
        ),
        Message(role=RoleEnum.TOOL, content="['calculator.py']", name="list_files"),
    ]

    payload = messages_to_ollama(messages)

    assert payload[0] == {"role": "system", "content": SYSTEM_PROMPT}
    assert payload[1] == {"role": "user", "content": "What files are here?"}
    assert payload[2]["role"] == "assistant"
    assert payload[2]["tool_calls"] == [
        {
            "type": "function",
            "function": {"name": "list_files", "arguments": {"path": "."}},
        }
    ]
    assert payload[3] == {
        "role": "tool",
        "tool_name": "list_files",
        "content": "['calculator.py']",
    }


def test_response_to_message_parses_tool_calls_with_synthetic_ids() -> None:
    message = response_to_message(
        {
            "message": {
                "role": "assistant",
                "content": "",
                "tool_calls": [
                    {
                        "type": "function",
                        "function": {
                            "name": "read_file",
                            "arguments": {"path": "calculator.py"},
                        },
                    }
                ],
            }
        }
    )

    assert message.role == RoleEnum.ASSISTANT
    assert message.content == ""
    assert len(message.tool_calls) == 1
    assert message.tool_calls[0].id == "call_0"
    assert message.tool_calls[0].name == "read_file"
    assert message.tool_calls[0].arguments == {"path": "calculator.py"}


def test_ollama_generate_streams_think_and_content() -> None:
    registry = build_default_registry(workspace=FIXTURE)
    captured: dict[str, object] = {}
    tokens: list[tuple[str, str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        captured["body"] = json.loads(request.content.decode())
        chunks = [
            {"message": {"role": "assistant", "thinking": "Plan…"}, "done": False},
            {"message": {"role": "assistant", "content": "Here "}, "done": False},
            {"message": {"role": "assistant", "content": "are the files."}, "done": False},
            {"message": {"role": "assistant", "content": ""}, "done": True,
             "prompt_eval_count": 12, "eval_count": 4},
        ]
        payload = "\n".join(json.dumps(chunk) for chunk in chunks) + "\n"
        return httpx.Response(200, content=payload.encode())

    transport = httpx.MockTransport(handler)
    client = httpx.Client(transport=transport)
    model = OllamaModel(
        registry,
        model="qwen3:4b",
        host="http://ollama.test",
        client=client,
    )

    result = model.generate(
        [Message(role=RoleEnum.USER, content="List the workspace")],
        on_token=lambda kind, delta: tokens.append((kind, delta)),
    )

    assert result.content == "Here are the files."
    assert result.usage.input_tokens == 12
    assert result.usage.output_tokens == 4
    assert result.usage.total_tokens == 16
    assert result.usage.complete
    assert result.tool_calls == []
    assert tokens == [
        ("thinking", "Plan…"),
        ("content", "Here "),
        ("content", "are the files."),
    ]
    assert captured["url"] == "http://ollama.test/api/chat"
    body = captured["body"]
    assert isinstance(body, dict)
    assert body["model"] == "qwen3:4b"
    assert body["stream"] is True
    assert body["think"] is True
    assert body["messages"][0]["role"] == "system"
    tool_names = [tool["function"]["name"] for tool in body["tools"]]
    assert tool_names == ["git_diff", "list_files", "read_file", "search_files"]


@pytest.mark.parametrize("chunks, error", [
    ([
        {"message": {"content": '{"summarized_through_message_index":'}},
        {"message": {"content": "3}"}, "done": True},
    ], None),
    ([{"message": {"content": "{}"}, "done": True}], ValidationError),
    ([{"message": {"content": '{"summarized_through_message_index":3}'}}], RuntimeError),
    ([{"done": True, "done_reason": "length"}], RuntimeError),
])
def test_ollama_generate_validates_model_specific_structured_output(chunks, error) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        assert body["model"] == "qwen3:4b"
        assert body["messages"][0] == {"role": "system", "content": CONTEXT_COMPACTION_SYSTEM_PROMPT}
        assert body["format"] == ContextCompaction.model_json_schema()
        assert body["think"] is False
        assert "tools" not in body
        assert body["options"]["num_ctx"] == 4096
        return httpx.Response(200, text="\n".join(json.dumps(chunk) for chunk in chunks))

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        engine = OllamaModel(build_default_registry(workspace=FIXTURE), client=client)

        def generate():
            return engine.generate(
                [Message(role=RoleEnum.USER, content="Transcript prefix")],
                model="qwen3:4b", system_prompt=CONTEXT_COMPACTION_SYSTEM_PROMPT,
                response_schema=ContextCompaction, options={"num_ctx": 4096},
            )

        if error is None:
            assert generate().summarized_through_message_index == 3
        else:
            with pytest.raises(error):
                generate()
        assert engine.request_body([])["model"] == engine.model
        assert engine.request_body([])["tools"]


def test_strip_leaked_thinking() -> None:
    from harness.providers.ollama_model import strip_leaked_thinking

    raw = "hidden plan</think>\n\nVisible answer"
    assert strip_leaked_thinking(raw) == "Visible answer"


def test_ollama_generate_wraps_http_errors() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, text="boom")

    client = httpx.Client(transport=httpx.MockTransport(handler))
    model = OllamaModel(
        build_default_registry(workspace=FIXTURE),
        client=client,
    )

    with pytest.raises(RuntimeError, match="ollama request failed"):
        model.generate([Message(role=RoleEnum.USER, content="hi")])


def test_liquid_template_keeps_tool_calls_in_rendered_content() -> None:
    calls = [
        ToolCall(id="one", name="read_file", arguments={"path": "src/it's.py"}),
        ToolCall(id="two", name="list_files", arguments={"path": "."}),
    ]
    messages = [
        Message(role=RoleEnum.USER, content="Find the issue"),
        Message(role=RoleEnum.ASSISTANT, content="Inspecting the implementation.", tool_calls=calls),
        Message(role=RoleEnum.TOOL, name="read_file", content="def broken(): pass"),
        Message(role=RoleEnum.TOOL, name="list_files", content="['src/']"),
    ]
    liquid = messages_to_ollama(messages, model="LiquidAI/lfm2.5-1.2b-instruct:latest")
    content = liquid[2]["content"]
    assert content.startswith("<|tool_call_start|>[")
    assert content.endswith("<|tool_call_end|>Inspecting the implementation.")
    # The template must be able to render the requested actions even when it
    # ignores tool_calls metadata. Escaped arguments remain valid Python syntax.
    import ast
    serialized = content.split("<|tool_call_start|>")[1].split("<|tool_call_end|>")[0]
    tree = ast.parse(serialized, mode="eval")
    assert [call.func.id for call in tree.body.elts] == ["read_file", "list_files"]
    assert ast.literal_eval(tree.body.elts[0].keywords[0].value) == "src/it's.py"
    assert liquid[3]["role"] == "tool"
    assert liquid[3]["content"] == "def broken(): pass"
    standard = messages_to_ollama(messages, model="qwen3:4b")
    assert standard[2]["content"] == "Inspecting the implementation."
    assert liquid[2]["tool_calls"] == standard[2]["tool_calls"]


@pytest.mark.parametrize("data, expected", [
    ({}, None),
    ({"prompt_eval_count": 0, "eval_count": 0}, (0, 0, 0, True)),
    ({"prompt_eval_count": 7}, (7, None, None, False)),
    ({"eval_count": 3}, (None, 3, None, False)),
    ({"prompt_eval_count": -1, "eval_count": True}, None),
    ({"prompt_eval_count": "10", "eval_count": None}, None),
])
def test_usage_preserves_unknown_and_zero_counts(data, expected) -> None:
    from harness.providers.ollama_model import usage_from_response
    usage = usage_from_response(data)
    if expected is None:
        assert usage is None
    else:
        assert (usage.input_tokens, usage.output_tokens, usage.total_tokens, usage.complete) == expected
