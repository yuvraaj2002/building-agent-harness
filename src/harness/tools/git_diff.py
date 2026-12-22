from __future__ import annotations

import os
import shutil
from collections.abc import Callable
from pathlib import Path

from harness.process import capture_bounded
from harness.tools.git_pagination import GIT_BYTE_OFFSET_PARAMETER, format_git_text
from harness.tools.tool_limits import ToolLimits
from harness.workspaces.paths import Workspace
from harness.types.tool_result import ToolError

DEFAULT_MAX_BYTES = ToolLimits.GIT_DIFF_MAX_BYTES

GIT_DIFF_PARAMETERS: dict[str, object] = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "path": {
            "type": "string",
            "minLength": 1,
            "maxLength": ToolLimits.PATH_CHARS,
            "description": (
                "Workspace-relative file or directory to limit the diff. Defaults to '.'."
            ),
        },
        "staged": {
            "type": "boolean",
            "description": "If true, show staged (--cached) diff instead of unstaged.",
        },
        "byte_offset": GIT_BYTE_OFFSET_PARAMETER,
        "max_bytes": {
            "type": "integer",
            "minimum": 1,
            "maximum": DEFAULT_MAX_BYTES,
            "description": f"Maximum bytes to return (default {DEFAULT_MAX_BYTES}).",
        },
    },
    "required": [],
}


def make_git_diff(workspace: Path) -> Callable[..., str | dict[str, object]]:
    """Build a git_diff tool bound to a workspace root (requires a git work tree)."""

    paths = Workspace(workspace)
    root = paths.root

    def git_diff(
        path: str = ".",
        staged: bool = False,
        max_bytes: int = DEFAULT_MAX_BYTES,
        byte_offset: int | None = None,
    ) -> str | dict[str, object]:
        if max_bytes <= 0:
            raise ValueError("max_bytes must be positive")
        if shutil.which("git") is None:
            raise ToolError("dependency_missing", "git executable not found on PATH")

        target = paths.resolve(path)
        rel = target.relative_to(root).as_posix()
        if rel == ".":
            pathspec = "."
        else:
            pathspec = rel

        base = [
            "env", *[f"-u{key}" for key in os.environ if key.startswith("GIT_")],
            "GIT_NO_LAZY_FETCH=1", "GIT_TERMINAL_PROMPT=0", "git", "--no-pager",
            "--literal-pathspecs", "--no-replace-objects", "--no-optional-locks",
            "-c", "core.fsmonitor=false", "-C", str(root),
        ]
        _require_git_work_tree(base)

        argv = [*base, "diff", "--no-ext-diff", "--no-textconv", "--no-color"]
        if staged:
            argv.append("--cached")
        argv.extend(["--", pathspec])

        code, stdout, stderr, truncated = capture_bounded(
            argv, max_bytes, ToolLimits.GIT_DIFF_TIMEOUT_SECONDS, stdout_offset=byte_offset or 0,
        )
        if truncated and stderr:
            raise ToolError("command_failed", stderr.decode("utf-8", errors="replace"))
        if not truncated and code != 0:
            detail = (stderr or stdout or b"git diff failed").decode("utf-8", errors="replace").strip()
            raise ToolError("command_failed", detail)
        page = format_git_text(stdout, truncated, max_bytes, byte_offset)
        if not truncated and isinstance(page, str) and not page.strip():
            kind = "staged" if staged else "unstaged"
            return f"(no {kind} changes under {pathspec})"
        return page

    return git_diff


def _require_git_work_tree(base: list[str]) -> None:
    code, stdout, stderr, truncated = capture_bounded(
        [*base, "rev-parse", "--is-inside-work-tree"],
        ToolLimits.GIT_METADATA_BYTES, ToolLimits.GIT_TIMEOUT_SECONDS,
    )
    if truncated or code != 0 or stdout.strip() != b"true":
        detail = (stderr or stdout or b"not a git repository").decode("utf-8", errors="replace").strip()
        raise ToolError("not_git_repository", f"workspace is not a git work tree: {detail}")
