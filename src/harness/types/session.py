from pydantic import BaseModel, Field

from harness.types.message import Message


class Session(BaseModel):
    """Running conversation the harness advances turn by turn."""

    id: str = Field(description="Stable session identifier.")
    messages: list[Message] = Field(
        default_factory=list,
        description="Ordered conversation history for this session.",
    )
