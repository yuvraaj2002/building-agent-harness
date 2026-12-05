from harness.enums import RoleEnum
from harness.types import Message, ToolCall


class FakeModel:
    """Deterministic stand-in for an LLM.

    Script:
    - After a user message → propose one ``echo`` tool call.
    - After a tool message → return a final assistant answer.
    - Otherwise → short no-op assistant reply.
    """

    def generate(self, messages: list[Message]) -> Message:
        if not messages:
            raise ValueError("FakeModel.generate requires at least one message")

        last = messages[-1]

        if last.role == RoleEnum.USER:
            return Message(
                role=RoleEnum.ASSISTANT,
                content="",
                tool_calls=[
                    ToolCall(
                        id="call_1",
                        name="echo",
                        arguments={"text": last.content},
                    )
                ],
            )

        if last.role == RoleEnum.TOOL:
            return Message(
                role=RoleEnum.ASSISTANT,
                content=f"Finished. Tool reported: {last.content}",
            )

        return Message(
            role=RoleEnum.ASSISTANT,
            content="No further action from fake model.",
        )
