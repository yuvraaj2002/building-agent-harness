from harness.enums import RoleEnum
from harness.providers import FakeModel
from harness.types import Message, Session, ToolCall


def _stub_execute(tool_call: ToolCall) -> Message:
    """Temporary in-loop tool execution until a real tool registry exists."""
    if tool_call.name == "echo":
        text = str(tool_call.arguments.get("text", ""))
        body = f"ok: {text}"
    else:
        body = f"error: unknown tool '{tool_call.name}'"

    return Message(role=RoleEnum.TOOL, content=body)


def advance(session: Session, model: FakeModel) -> list[Message]:
    """Call the model and stub-run tool calls until the model returns a final reply.

    Returns the new messages appended during this advance (assistant / tool / final).
    """
    produced: list[Message] = []

    while True:
        response = model.generate(session.messages)
        session.messages.append(response)
        produced.append(response)

        if not response.tool_calls:
            break

        for tool_call in response.tool_calls:
            tool_message = _stub_execute(tool_call)
            session.messages.append(tool_message)
            produced.append(tool_message)

    return produced
