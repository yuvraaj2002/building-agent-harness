from pydantic import BaseModel, Field

from harness.enums import RoleEnum
from harness.types.tool_call import ToolCall


class Message(BaseModel):
    """One turn in the conversation passed through the harness."""

    role: RoleEnum
    content: str = Field(default="", description="Text body; may be empty for tool-only assistant turns.")
    tool_calls: list[ToolCall] = Field(
        default_factory=list,
        description="Tool invocations proposed on assistant turns; empty for other roles.",
    )
