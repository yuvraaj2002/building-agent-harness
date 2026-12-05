from harness.enums import RoleEnum
from harness.providers import FakeModel
from harness.tools import ToolRegistry
from harness.types import Message, Session, ToolResult


def tool_result_to_message(tool_result: ToolResult) -> Message:
    """Turn a ToolResult into the tool-role message the model sees next."""
    if tool_result.error is not None:
        content = tool_result.error
    else:
        content = str(tool_result.result)
    return Message(role=RoleEnum.TOOL, content=content)


def advance(
    session: Session,
    model: FakeModel,
    registry: ToolRegistry,
) -> list[Message]:
    """Call the model and run tool calls until the model returns a final reply.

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
            tool_result = registry.execute(tool_call)
            tool_message = tool_result_to_message(tool_result)
            session.messages.append(tool_message)
            produced.append(tool_message)

    return produced
