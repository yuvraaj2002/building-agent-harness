from pydantic import BaseModel, Field


class ToolCall(BaseModel):
    """A tool invocation proposed by the model for the harness to validate and run."""

    id: str = Field(description="Stable id used to correlate this call with its ToolResult.")
    name: str = Field(description="Registered tool name to invoke.")
    arguments: dict[str, object] = Field(
        default_factory=dict,
        description="Arguments the model wants to pass to the tool.",
    )
