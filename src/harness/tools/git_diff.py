from __future__ import annotations

import shutil
from collections.abc import Callable
from pathlib import Path

from harness.process import capture_bounded
from harness.tools.registry import ToolRegistry
from harness.types.tool_result import ToolError

DEFAULT_MAX_BYTES = 50_000

GIT_DIFF_PARAMETERS: dict[str, object] = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "path": {
            "type": "string",
            "minLength": 1,
            "maxLength": 4096,
            "description": (
                "Workspace-relative file or directory to limit the diff. Defaults to '.'."
            ),
        },
        "staged": {
            "type": "boolean",
            "description": "If true, show staged (--cached) diff instead of unstaged.",
        },
        "max_bytes": {
            "type": "integer",
            "minimum": 1,
            "maximum": DEFAULT_MAX_BYTES,
            "description": f"Maximum bytes to return (default {DEFAULT_MAX_BYTES}).",
        },
    },
    "required": [],
}


def make_git_diff(workspace: Path) -> Callable[..., str]:
    """Build a git_diff tool bound to a workspace root (requires a git work tree)."""

    root = workspace.resolve()

    def git_diff(
        path: str = ".",
        staged: bool = False,
        max_bytes: int = DEFAULT_MAX_BYTES,
    ) -> str:
        if max_bytes <= 0:
            raise ValueError("max_bytes must be positive")
        if shutil.which("git") is None:
            raise ToolError("dependency_missing", "git executable not found on PATH")

        target = ToolRegistry.resolve_in_workspace(root, path)
        rel = target.relative_to(root).as_posix()
        if rel == ".":
            pathspec = "."
        else:
            pathspec = rel

        _require_git_work_tree(root)

        argv = ["git", "--literal-pathspecs", "-C", str(root), "diff",
                "--no-ext-diff", "--no-textconv", "--no-color"]
        if staged:
            argv.append("--cached")
        argv.extend(["--", pathspec])

        code, stdout, stderr, truncated = capture_bounded(argv, max_bytes, 30)
        if truncated and stderr:
            raise ToolError("command_failed", stderr.decode("utf-8", errors="replace"))
        if not truncated and code != 0:
            detail = (stderr or stdout or b"git diff failed").decode("utf-8", errors="replace").strip()
            raise ToolError("command_failed", detail)
        text = stdout.decode("utf-8", errors="replace")
        if truncated:
            return f"{text}\n\n[truncated: output exceeded {max_bytes} bytes]"
        if not text.strip():
            kind = "staged" if staged else "unstaged"
            return f"(no {kind} changes under {pathspec})"
        return text

    return git_diff


def _require_git_work_tree(root: Path) -> None:
    code, stdout, stderr, truncated = capture_bounded(
        ["git", "-C", str(root), "rev-parse", "--is-inside-work-tree"], 4096, 10,
    )
    if truncated or code != 0 or stdout.strip() != b"true":
        detail = (stderr or stdout or b"not a git repository").decode("utf-8", errors="replace").strip()
        raise ToolError("not_git_repository", f"workspace is not a git work tree: {detail}")
