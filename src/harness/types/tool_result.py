from typing import Literal

from pydantic import BaseModel, Field, model_validator


class ToolError(ValueError):
    """An expected tool failure with a stable code."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


class ToolResult(BaseModel):
    """Outcome of executing a ToolCall — success payload and/or an error."""

    tool_call_id: str = Field(description="Must match the ToolCall.id this result belongs to.")
    result: object | None = Field(
        default=None,
        description="Typed or serializable tool output on success.",
    )
    error: str | None = Field(
        default=None,
        description="Human-readable failure reason when execution did not succeed.",
    )

    error_code: Literal[
        "unknown_tool", "invalid_arguments", "path_outside_workspace", "not_found",
        "wrong_path_type", "permission_denied", "invalid_encoding", "timeout",
        "io_error", "execution_failed", "binary_file", "invalid_regex",
        "dependency_missing", "command_failed", "not_git_repository",
    ] | None = Field(default=None, description="Stable machine-readable failure code.")

    @model_validator(mode="after")
    def require_result_or_error(self) -> "ToolResult":
        if self.result is None and self.error is None:
            raise ValueError("ToolResult requires at least one of result or error")
        return self
