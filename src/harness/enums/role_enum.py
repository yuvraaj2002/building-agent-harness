from enum import Enum


class RoleEnum(str, Enum):
    """Who authored a message in the agent conversation."""

    SYSTEM = "system"
    USER = "user"
    ASSISTANT = "assistant"
    TOOL = "tool"
