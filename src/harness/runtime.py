from harness.enums import RoleEnum
from harness.providers.model import Model
from harness.tools import ToolRegistry
from harness.types import Message, Session


class AgentRuntime:
    """Engine that drives one agent turn: model ↔ tools until a final reply."""

    def __init__(self, model: Model, registry: ToolRegistry) -> None:
        self.model = model
        self.registry = registry

    def advance(self, session: Session) -> list[Message]:
        """Call the model and run tool calls until the model returns a final reply.

        Returns the new messages appended during this advance (assistant / tool / final).
        """
        produced: list[Message] = []

        while True:
            response = self.model.generate(session.messages)
            session.messages.append(response)
            produced.append(response)

            if not response.tool_calls:
                break

            for tool_call in response.tool_calls:
                tool_result = self.registry.execute(tool_call)
                content = (
                    tool_result.error
                    if tool_result.error is not None
                    else str(tool_result.result)
                )
                tool_message = Message(
                    role=RoleEnum.TOOL,
                    content=content,
                    name=tool_call.name,
                )
                session.messages.append(tool_message)
                produced.append(tool_message)

        return produced
