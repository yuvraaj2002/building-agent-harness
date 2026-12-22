import os
import re
import shutil
from collections.abc import Callable
from pathlib import Path, PurePosixPath

from harness.process import capture_bounded
from harness.tools.git_pagination import GIT_BYTE_OFFSET_PARAMETER, format_git_text
from harness.tools.tool_limits import ToolLimits
from harness.types.tool_result import ToolError

DEFAULT_MAX_BYTES = ToolLimits.GIT_SHOW_MAX_BYTES
_REVISION = re.compile(r"HEAD|[0-9a-fA-F]{4,64}")

GIT_SHOW_PARAMETERS: dict[str, object] = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "revision": {
            "type": "string",
            "pattern": r"^(?:HEAD|[0-9a-fA-F]{4,64})$",
            "description": "HEAD or a Git commit ID. Defaults to HEAD; for later pages reuse the returned commit_id.",
        },
        "path": {
            "type": "string",
            "minLength": 1,
            "maxLength": ToolLimits.PATH_CHARS,
            "description": (
                "Workspace-relative tracked text file to read at the revision. "
                "Omit to show commit metadata and a workspace-scoped patch."
            ),
        },
        "byte_offset": GIT_BYTE_OFFSET_PARAMETER,
        "max_bytes": {
            "type": "integer",
            "minimum": 1,
            "maximum": DEFAULT_MAX_BYTES,
            "description": f"Maximum bytes of Git output (default {DEFAULT_MAX_BYTES}).",
        },
    },
    "required": [],
}


def make_git_show(workspace: Path) -> Callable[..., str | dict[str, object]]:
    """Inspect Git history without using file contents from the live worktree."""
    root = workspace.resolve()

    def git_show(
        revision: str = "HEAD",
        path: str | None = None,
        max_bytes: int = DEFAULT_MAX_BYTES,
        byte_offset: int | None = None,
    ) -> str | dict[str, object]:
        if _REVISION.fullmatch(revision) is None or not 1 <= max_bytes <= DEFAULT_MAX_BYTES:
            raise ToolError("invalid_arguments", "Expected HEAD or a commit ID and a valid byte limit.")
        if path is not None:
            relative = PurePosixPath(path)
            if relative.is_absolute() or ".." in relative.parts:
                raise ToolError("path_outside_workspace", f"path escapes workspace: {path}")
            if not relative.parts or path.endswith("/") or "\0" in path:
                raise ToolError("invalid_arguments", "path must identify a tracked file")
        if shutil.which("git") is None:
            raise ToolError("dependency_missing", "git executable not found on PATH")

        argv = [
            "env", *[f"-u{key}" for key in os.environ if key.startswith("GIT_")],
            "GIT_NO_LAZY_FETCH=1", "GIT_TERMINAL_PROMPT=0", "git",
            "--no-pager", "--no-replace-objects", "--no-optional-locks",
            "-C", str(root),
        ]

        code, inside, _, truncated = capture_bounded(
            [*argv, "rev-parse", "--is-inside-work-tree"],
            ToolLimits.GIT_METADATA_BYTES, ToolLimits.GIT_TIMEOUT_SECONDS,
        )
        if code or truncated or inside.strip() != b"true":
            raise ToolError("not_git_repository", "workspace is not a Git work tree")

        code, revision_output, _, truncated = capture_bounded(
            [*argv, "rev-parse", "--verify", "--end-of-options", f"{revision}^{{commit}}"],
            ToolLimits.GIT_METADATA_BYTES, ToolLimits.GIT_TIMEOUT_SECONDS,
        )
        commit = revision_output.strip()
        if code or truncated or not re.fullmatch(rb"[0-9a-f]{40}|[0-9a-f]{64}", commit):
            raise ToolError("not_found", f"commit not found or ambiguous: {revision}")
        commit_id = commit.decode("ascii")

        if path is None:
            command = [
                *argv, "--literal-pathspecs", "show", "--format=medium", "--patch",
                "--no-notes", "--no-show-signature", "--no-color", "--no-ext-diff",
                "--no-textconv", "--no-renames", "--ignore-submodules=all", "--relative",
                commit_id, "--", ".",
            ]
        else:
            code, prefix, _, truncated = capture_bounded(
                [*argv, "rev-parse", "--show-prefix"],
                ToolLimits.GIT_PREFIX_BYTES, ToolLimits.GIT_TIMEOUT_SECONDS,
            )
            if code or truncated:
                raise ToolError("command_failed", "could not locate workspace within Git tree")
            tree_path = os.fsdecode(prefix.removesuffix(b"\n")) + relative.as_posix()
            command = [*argv, "cat-file", "blob", f"{commit_id}:{tree_path}"]

        code, output, stderr, truncated = capture_bounded(
            command, max_bytes, ToolLimits.GIT_TIMEOUT_SECONDS, stdout_offset=byte_offset or 0,
        )
        if (code and not truncated) or (truncated and stderr):
            if path is not None:
                raise ToolError("not_found", f"tracked file unavailable at {revision}: {path}")
            raise ToolError("command_failed", "could not show Git commit")
        if path is not None and b"\0" in output:
            raise ToolError("binary_file", f"binary file rejected: {path}")

        page = format_git_text(output, truncated, max_bytes, byte_offset, errors="strict" if path is not None else "replace")
        if isinstance(page, dict):
            page["commit_id"] = commit_id
        return page

    return git_show
