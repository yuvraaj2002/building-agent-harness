from pydantic import BaseModel, Field

from harness.types.role import Role


class Message(BaseModel):
    """One turn in the conversation passed through the harness."""

    role: Role
    content: str = Field(default="", description="Text body; may be empty for tool-only assistant turns.")
