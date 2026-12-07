from collections.abc import Callable

from harness.enums import RoleEnum
from harness.events import RuntimeEvent
from harness.providers.model import Model
from harness.tools import ToolRegistry
from harness.types import Message, Session

EventSink = Callable[[RuntimeEvent], None]


class AgentRuntime:
    """Engine that drives one agent turn: model ↔ tools until a final reply."""

    def __init__(self, model: Model, registry: ToolRegistry) -> None:
        self.model = model
        self.registry = registry

    def advance(
        self,
        session: Session,
        *,
        on_event: EventSink | None = None,
    ) -> list[Message]:
        """Call the model and run tool calls until the model returns a final reply.

        Emits RuntimeEvents via on_event when provided (for SSE / UI bridges).
        Returns the new messages appended during this advance (assistant / tool / final).
        """
        produced: list[Message] = []

        def emit(event_type: str, data: dict) -> None:
            if on_event is not None:
                on_event(RuntimeEvent(type=event_type, data=data))  # type: ignore[arg-type]

        def on_token(kind: str, delta: str) -> None:
            if kind == "thinking":
                emit("thinking", {"delta": delta})
            elif kind == "content":
                emit("assistant", {"delta": delta})

        while True:
            response = self.model.generate(
                session.messages,
                on_token=on_token if on_event is not None else None,
            )
            session.append_message(response)
            produced.append(response)

            if response.tool_calls:
                for tool_call in response.tool_calls:
                    emit(
                        "tool_call",
                        {
                            "id": tool_call.id,
                            "name": tool_call.name,
                            "arguments": tool_call.arguments,
                        },
                    )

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
                    session.append_message(tool_message)
                    produced.append(tool_message)
                    emit(
                        "tool_result",
                        {
                            "tool_call_id": tool_result.tool_call_id,
                            "name": tool_call.name,
                            "result": tool_result.result,
                            "error": tool_result.error,
                        },
                    )
                continue

            # Final answer: deltas may already have streamed; emit a complete marker.
            emit("assistant", {"content": response.content})
            break

        return produced
