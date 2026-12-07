from pathlib import Path

from harness.enums import RoleEnum
from harness.providers import FakeModel
from harness.runtime import AgentRuntime
from harness.tools import build_default_registry
from harness.types import Message, Session, ToolCall

FIXTURE = Path(__file__).resolve().parents[2] / "fixtures" / "calculator"


def test_advance_runs_tool_call_then_final_assistant_reply() -> None:
    session = Session(
        id="test-session",
        messages=[Message(role=RoleEnum.USER, content="What files are here?")],
    )
    runtime = AgentRuntime(
        model=FakeModel(),
        registry=build_default_registry(workspace=FIXTURE),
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
    assert "calculator.py" in tool_message.content
    assert final_assistant.tool_calls == []
    assert "calculator.py" in final_assistant.content

    assert session.messages[0].role == RoleEnum.USER
    assert session.messages[1:] == produced
    # FakeModel streams a content delta, then runtime emits the final assistant marker.
    assert events == ["tool_call", "tool_result", "assistant", "assistant"]



def test_advance_stops_when_model_returns_no_tool_calls() -> None:
    session = Session(
        id="test-session",
        messages=[Message(role=RoleEnum.TOOL, content="already done")],
    )
    runtime = AgentRuntime(model=FakeModel(), registry=build_default_registry())

    produced = runtime.advance(session)

    assert len(produced) == 1
    assert produced[0].role == RoleEnum.ASSISTANT
    assert produced[0].tool_calls == []
    assert "already done" in produced[0].content


def test_registry_execute_returns_tool_result_with_matching_id() -> None:
    registry = build_default_registry(workspace=FIXTURE)
    tool_call = ToolCall(id="call_9", name="list_files", arguments={"path": "."})

    tool_result = registry.execute(tool_call)

    assert tool_result.tool_call_id == "call_9"
    assert isinstance(tool_result.result, list)
    assert "calculator.py" in tool_result.result
    assert tool_result.error is None


def test_registry_execute_unknown_tool_sets_error() -> None:
    registry = build_default_registry(workspace=FIXTURE)
    tool_call = ToolCall(id="call_2", name="missing", arguments={})

    tool_result = registry.execute(tool_call)

    assert tool_result.tool_call_id == "call_2"
    assert tool_result.result is None
    assert tool_result.error == "unknown tool 'missing'"
