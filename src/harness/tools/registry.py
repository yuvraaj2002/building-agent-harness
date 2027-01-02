import subprocess
from collections.abc import Callable, Collection
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Self

from jsonschema import Draft202012Validator, validators

from harness.tools.tool_limits import ToolLimits
from harness.types import ToolCall, ToolResult, ToolSpec
from harness.types.tool_result import ToolError

if TYPE_CHECKING:
    from harness.skills.registry import SkillRegistry


@dataclass(frozen=True)
class _BuiltinTool:
    name: str
    description: str
    parameters: dict[str, object]
    make_handler: Callable[[Path], Callable[..., object]]


class ToolRegistry:
    """Name → ToolSpec map used to validate and execute model-proposed tool calls."""

    # Tool handlers expect Python integers, not JSON numbers such as 1.0 or booleans.
    _argument_validator = validators.extend(
        Draft202012Validator,
        type_checker=Draft202012Validator.TYPE_CHECKER.redefine(
            "integer", lambda checker, value: type(value) is int,
        ),
    )

    _SKILL_META_TOOLS = frozenset({"load_skill", "search_skills"})

    def __init__(self) -> None:
        self._tools: dict[str, ToolSpec] = {}
        self.skills_registry: SkillRegistry | None = None
        self._active_allowed_tools: set[str] | None = None

    def restrict_allowed_tools(self, tools: Collection[str]) -> None:
        """Restrict tool execution to the given tool names plus skill meta-tools."""
        self._active_allowed_tools = set(tools)

    def reset_skill_tool_restrictions(self) -> None:
        """Clear any active skill allowed-tools restriction."""
        self._active_allowed_tools = None

    def register(self, spec: ToolSpec) -> None:
        if spec.name in self._tools:
            raise ValueError(f"tool already registered: {spec.name}")
        self._argument_validator.check_schema(spec.parameters)
        self._tools[spec.name] = spec

    def specs(self) -> list[ToolSpec]:
        """Return every available tool spec in name order for the model adapter.

        Request:
            registry.specs() — no arguments; uses this registry's registered tools.

        Response:
            A list[ToolSpec], sorted by tool name (empty if no tools are registered).
            Each object contains name, description, parameters (argument JSON
            schema), and handler (the Python function that executes the tool).
            Names are fields inside the objects, not separate (name, spec) pairs.
            The adapter sends name, description, and parameters to the model;
            the handler stays in Python.

        Example (with edit tools enabled):
            specs = registry.specs()
            specs[0].name         # "apply_patch"
            specs[0].description  # "Apply a unified diff..."
            specs[0].parameters   # JSON schema for accepted arguments
            specs[0].handler      # Python function that runs the tool

            # Extract names when only tool names are needed:
            [spec.name for spec in specs]  # ["apply_patch", "git_diff", ...]
        """
        return [self._tools[name] for name in sorted(self._tools)]

    def is_registered(self, name: str) -> bool:
        return name in self._tools

    def execute(
        self, tool_call: ToolCall, *, before_invoke: Callable[[], None] | None = None,
    ) -> ToolResult:
        # Given a tool name get its toolspec object
        spec = self._tools.get(tool_call.name)
        if spec is None:
            return ToolResult(
                tool_call_id=tool_call.id,
                error_code="unknown_tool",
                error=f"unknown tool '{tool_call.name}'",
            )

        if (
            self._active_allowed_tools is not None
            and tool_call.name not in self._active_allowed_tools
            and tool_call.name not in self._SKILL_META_TOOLS
        ):
            return ToolResult(
                tool_call_id=tool_call.id,
                error_code="permission_denied",
                error=f"tool '{tool_call.name}' is not permitted by the active skill's allowed-tools policy",
            )

        errors = list(self._argument_validator(spec.parameters).iter_errors(tool_call.arguments))
        if errors:
            error = errors[0]
            location = ".".join(str(part) for part in error.absolute_path) or "arguments"
            return ToolResult(
                tool_call_id=tool_call.id,
                error_code="invalid_arguments",
                error=f"invalid arguments at {location}: {error.message}",
            )

        # A dispatch guard may abort before execution; it is not a tool failure.
        if before_invoke is not None:
            before_invoke()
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

    @classmethod
    def builtin_tool_names(cls) -> frozenset[str]:
        """Return all built-in tool names, regardless of workspace availability."""
        return frozenset(tool.name for tool in cls._builtin_tools(allow_edits=True, git_enabled=True))

    @classmethod
    def with_workspace_tools(
        cls, workspace: Path | None = None, *, allow_edits: bool = False, git_enabled: bool = True,
        disabled_tools: Collection[str] = (),
    ) -> Self:
        """Create a workspace registry without the disabled built-in tools."""
        registry = cls()
        if workspace is None:
            return registry

        root = workspace.resolve()
        if not root.is_dir():
            raise ValueError(f"workspace is not a directory: {root}")

        disabled = frozenset(disabled_tools)
        for tool in cls._builtin_tools(allow_edits=allow_edits, git_enabled=git_enabled):
            if tool.name not in disabled:
                registry.register(ToolSpec(tool.name, tool.description, tool.parameters, tool.make_handler(root)))
        return registry

    # Keep the original entry point for existing callers.
    from_workspace = with_workspace_tools

    @staticmethod
    def _builtin_tools(*, allow_edits: bool, git_enabled: bool) -> list[_BuiltinTool]:
        from harness.tools.glob_files import GLOB_FILES_PARAMETERS, make_glob_files
        from harness.tools.list_files import LIST_FILES_PARAMETERS, make_list_files
        from harness.tools.read_files import READ_FILES_PARAMETERS, make_read_files
        from harness.tools.search_files import SEARCH_FILES_PARAMETERS, make_search_files

        tools = [
            _BuiltinTool(
                name="glob_files",
                description=(
                    "Find files by filename or relative-path glob without reading their content. "
                    "Skips generated trees and symlinks; reports scan limits. Use before reading unfamiliar paths."
                ),
                parameters=GLOB_FILES_PARAMETERS,
                make_handler=make_glob_files,
            ),
            _BuiltinTool(
                name="read_files",
                description=(
                    f"Read one to {ToolLimits.BATCH_MAX_FILES} UTF-8 files or inclusive line ranges, "
                    "with per-file errors. For exact byte paging, set byte_offset=0 on an item "
                    "and reuse the next_byte_offset in its content."
                ),
                parameters=READ_FILES_PARAMETERS,
                make_handler=make_read_files,
            ),
            _BuiltinTool(
                name="list_files",
                description=(
                    "List a bounded page of files/directories under a workspace-relative path. "
                    "Returns entries and next_offset; pass next_offset as offset for more. "
                    "Discover the codebase before code reviews, bug investigations, "
                    "and architecture questions."
                ),
                parameters=LIST_FILES_PARAMETERS,
                make_handler=make_list_files,
            ),
            _BuiltinTool(
                name="search_files",
                description=(
                    "Search workspace text with ripgrep; returns matching paths, line numbers, and bounded snippets. "
                    "Use literal=true for plain text or glob to narrow the file types. "
                    "Pass next_offset as offset with unchanged arguments. An incomplete page may omit matches."
                ),
                parameters=SEARCH_FILES_PARAMETERS,
                make_handler=make_search_files,
            ),
        ]

        if git_enabled:
            from harness.tools.git_diff import GIT_DIFF_PARAMETERS, make_git_diff
            from harness.tools.git_log import GIT_LOG_PARAMETERS, make_git_log
            from harness.tools.git_show import GIT_SHOW_PARAMETERS, make_git_show
            from harness.tools.git_status import GIT_STATUS_PARAMETERS, make_git_status

            tools.extend([
                _BuiltinTool(
                    name="git_log",
                    description=(
                        "Browse recent workspace commits or history for a relative path. "
                        "Returns commit IDs for git_show. Paginate with next_offset."
                    ),
                    parameters=GIT_LOG_PARAMETERS,
                    make_handler=make_git_log,
                ),
                _BuiltinTool(
                    name="git_diff",
                    description=(
                        "Show git diff for the workspace (unstaged by default, or staged). "
                        "Requires the workspace to be inside a git work tree. "
                        "Use byte_offset=0 to start a page and next_byte_offset to continue. "
                        "Keep the working tree and index unchanged between calls."
                    ),
                    parameters=GIT_DIFF_PARAMETERS,
                    make_handler=make_git_diff,
                ),
                _BuiltinTool(
                    name="git_status",
                    description=(
                        "List staged, unstaged, and untracked paths in the workspace. "
                        "Pass next_offset back as offset to continue with the same path and unchanged workspace."
                    ),
                    parameters=GIT_STATUS_PARAMETERS,
                    make_handler=make_git_status,
                ),
                _BuiltinTool(
                    name="git_show",
                    description=(
                        "Inspect a commit and its workspace-scoped patch, or read a tracked text file "
                        "at HEAD or a commit ID. Start a page with byte_offset=0, then reuse "
                        "the returned commit_id as revision and next_byte_offset as byte_offset."
                    ),
                    parameters=GIT_SHOW_PARAMETERS,
                    make_handler=make_git_show,
                ),
            ])

        if allow_edits:
            from harness.tools.apply_patch import APPLY_PATCH_PARAMETERS, make_apply_patch

            tools.append(_BuiltinTool(
                name="apply_patch",
                description="Apply a unified diff to create, update, or delete workspace text files.",
                parameters=APPLY_PATCH_PARAMETERS,
                make_handler=make_apply_patch,
            ))

        return tools
