from pathlib import Path
import subprocess

from harness.tools.errors import ToolError

from jsonschema import Draft202012Validator, validators

from harness.tools.git_diff import GIT_DIFF_PARAMETERS, make_git_diff
from harness.tools.list_files import LIST_FILES_PARAMETERS, make_list_files
from harness.tools.read_file import READ_FILE_PARAMETERS, make_read_file
from harness.tools.search_files import SEARCH_FILES_PARAMETERS, make_search_files
from harness.types import ToolCall, ToolResult, ToolSpec


# Tool handlers expect Python integers, not JSON numbers such as 1.0 or booleans.
ArgumentValidator = validators.extend(
    Draft202012Validator,
    type_checker=Draft202012Validator.TYPE_CHECKER.redefine(
        "integer", lambda checker, value: type(value) is int,
    ),
)


class ToolRegistry:
    """Name → ToolSpec map used to validate and execute model-proposed tool calls."""

    def __init__(self) -> None:
        self._tools: dict[str, ToolSpec] = {}

    def register(self, spec: ToolSpec) -> None:
        if spec.name in self._tools:
            raise ValueError(f"tool already registered: {spec.name}")
        ArgumentValidator.check_schema(spec.parameters)
        self._tools[spec.name] = spec

    def get(self, name: str) -> ToolSpec | None:
        return self._tools.get(name)

    def names(self) -> list[str]:
        return sorted(self._tools)

    def specs(self) -> list[ToolSpec]:
        return [self._tools[name] for name in self.names()]

    def execute(self, tool_call: ToolCall) -> ToolResult:
        spec = self._tools.get(tool_call.name)
        if spec is None:
            return ToolResult(
                tool_call_id=tool_call.id,
                error_code="unknown_tool",
                error=f"unknown tool '{tool_call.name}'",
            )

        errors = list(ArgumentValidator(spec.parameters).iter_errors(tool_call.arguments))
        if errors:
            error = errors[0]
            location = ".".join(str(part) for part in error.absolute_path) or "arguments"
            return ToolResult(
                tool_call_id=tool_call.id,
                error_code="invalid_arguments",
                error=f"invalid arguments at {location}: {error.message}",
            )

        try:
            result = spec.handler(**tool_call.arguments)
        except Exception as exc:  # noqa: BLE001 - failures become tool observations
            if isinstance(exc, ToolError):
                code = exc.code
            elif isinstance(exc, FileNotFoundError):
                code = "not_found"
            elif isinstance(exc, (IsADirectoryError, NotADirectoryError)):
                code = "wrong_path_type"
            elif isinstance(exc, PermissionError):
                code = "permission_denied"
            elif isinstance(exc, UnicodeError):
                code = "invalid_encoding"
            elif isinstance(exc, subprocess.TimeoutExpired):
                code = "timeout"
            elif isinstance(exc, OSError):
                code = "io_error"
            else:
                code = "execution_failed"
            return ToolResult(tool_call_id=tool_call.id, error=str(exc), error_code=code)

        return ToolResult(tool_call_id=tool_call.id, result=result)


def build_default_registry(workspace: Path | None = None) -> ToolRegistry:
    """Empty registry, or read-only file tools when a workspace is provided."""
    registry = ToolRegistry()

    if workspace is not None:
        root = workspace.resolve()
        if not root.is_dir():
            raise ValueError(f"workspace is not a directory: {root}")

        registry.register(
            ToolSpec(
                name="list_files",
                description=(
                    "List a bounded page of files/directories under a workspace-relative path. "
                    "Returns entries and next_offset; pass next_offset as offset for more. "
                    "Discover the codebase before code reviews, bug investigations, "
                    "and architecture questions."
                ),
                parameters=LIST_FILES_PARAMETERS,
                handler=make_list_files(root),
            )
        )
        registry.register(
            ToolSpec(
                name="read_file",
                description=(
                    "Read a UTF-8 text file under the workspace with optional inclusive "
                    "start_line/end_line (1-based) and a byte cap. "
                    "Inspect source code, tests, and documentation to find bugs "
                    "and analyze behavior."
                ),
                parameters=READ_FILE_PARAMETERS,
                handler=make_read_file(root),
            )
        )
        registry.register(
            ToolSpec(
                name="search_files",
                description=(
                    "Search workspace text files with a Python regex; "
                    "returns a page of matches (path, line, text) and next_offset. "
                    "Pass next_offset as offset with the same pattern/path for more. "
                    "Locate code relevant to a bug investigation or code review."
                ),
                parameters=SEARCH_FILES_PARAMETERS,
                handler=make_search_files(root),
            )
        )
        registry.register(
            ToolSpec(
                name="git_diff",
                description=(
                    "Show git diff for the workspace (unstaged by default, or staged). "
                    "Requires the workspace to be inside a git work tree. "
                    "Gather change evidence for code review and bug investigation."
                ),
                parameters=GIT_DIFF_PARAMETERS,
                handler=make_git_diff(root),
            )
        )

    return registry
