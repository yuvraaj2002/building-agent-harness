from harness.enums import RoleEnum
from harness.providers.model import TokenSink
from harness.types import Message, ToolCall


class FakeModel:
    """Deterministic stand-in for an LLM.

    Script:
    - After a user message → propose ``list_files`` on ``.``.
    - After a tool message → return a final assistant answer.
    - Otherwise → short no-op assistant reply.
    """

    def generate(
        self,
        messages: list[Message],
        *,
        on_token: TokenSink | None = None,
    ) -> Message:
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
                        name="list_files",
                        arguments={"path": "."},
                    )
                ],
            )

        if last.role == RoleEnum.TOOL:
            content = f"Finished. Tool reported: {last.content}"
            if on_token is not None:
                on_token("content", content)
            return Message(
                role=RoleEnum.ASSISTANT,
                content=content,
            )

        content = "No further action from fake model."
        if on_token is not None:
            on_token("content", content)
        return Message(
            role=RoleEnum.ASSISTANT,
            content=content,
        )
