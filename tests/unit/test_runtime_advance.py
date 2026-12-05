from harness.enums import RoleEnum
from harness.providers import FakeModel
from harness.runtime import advance, tool_result_to_message
from harness.tools import build_default_registry
from harness.types import Message, Session, ToolCall


def test_advance_runs_tool_call_then_final_assistant_reply() -> None:
    session = Session(
        id="test-session",
        messages=[Message(role=RoleEnum.USER, content="Fix division by zero")],
    )
    registry = build_default_registry()

    produced = advance(session, FakeModel(), registry)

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
    assert tool_call.name == "echo"
    assert tool_call.arguments == {"text": "Fix division by zero"}

    assert tool_message.content == "ok: Fix division by zero"
    assert final_assistant.tool_calls == []
    assert "ok: Fix division by zero" in final_assistant.content

    assert session.messages[0].role == RoleEnum.USER
    assert session.messages[1:] == produced


def test_advance_stops_when_model_returns_no_tool_calls() -> None:
    session = Session(
        id="test-session",
        messages=[Message(role=RoleEnum.TOOL, content="already done")],
    )

    produced = advance(session, FakeModel(), build_default_registry())

    assert len(produced) == 1
    assert produced[0].role == RoleEnum.ASSISTANT
    assert produced[0].tool_calls == []
    assert "already done" in produced[0].content


def test_registry_execute_returns_tool_result_with_matching_id() -> None:
    registry = build_default_registry()
    tool_call = ToolCall(id="call_9", name="echo", arguments={"text": "hi"})

    tool_result = registry.execute(tool_call)

    assert tool_result.tool_call_id == "call_9"
    assert tool_result.result == "ok: hi"
    assert tool_result.error is None


def test_registry_execute_unknown_tool_sets_error() -> None:
    registry = build_default_registry()
    tool_call = ToolCall(id="call_2", name="missing", arguments={})

    tool_result = registry.execute(tool_call)

    assert tool_result.tool_call_id == "call_2"
    assert tool_result.result is None
    assert tool_result.error == "unknown tool 'missing'"


def test_tool_result_to_message_uses_result_or_error() -> None:
    registry = build_default_registry()
    success = registry.execute(ToolCall(id="call_1", name="echo", arguments={"text": "x"}))
    failure = registry.execute(ToolCall(id="call_2", name="missing", arguments={}))

    assert tool_result_to_message(success) == Message(role=RoleEnum.TOOL, content="ok: x")
    assert tool_result_to_message(failure) == Message(
        role=RoleEnum.TOOL,
        content="unknown tool 'missing'",
    )
