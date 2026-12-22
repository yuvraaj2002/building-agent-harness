"""Read a bounded page of workspace-scoped commit history."""
import os
from pathlib import Path

from harness.process import capture_bounded
from harness.tools.tool_limits import ToolLimits
from harness.types.tool_result import ToolError
from harness.workspaces.paths import Workspace

MAX_OFFSET = ToolLimits.GIT_LOG_MAX_OFFSET

GIT_LOG_PARAMETERS = {
    "type": "object", "additionalProperties": False,
    "properties": {
        "path": {"type": "string", "minLength": 1, "maxLength": ToolLimits.PATH_CHARS},
        "offset": {"type": "integer", "minimum": 0, "maximum": MAX_OFFSET,
                   "description": "Use next_offset from the previous page with the same path and limit."},
        "limit": {"type": "integer", "minimum": 1, "maximum": ToolLimits.GIT_LOG_MAX_ENTRIES},
    }, "required": [],
}


def make_git_log(workspace: Path):
    paths = Workspace(workspace)
    root = paths.root

    def git_log(path: str = ".", offset: int = 0, limit: int = ToolLimits.GIT_LOG_DEFAULT_ENTRIES):
        target = paths.resolve(path)
        relative = target.relative_to(root).as_posix()
        argv = [
            "env", *[f"-u{key}" for key in os.environ if key.startswith("GIT_")],
            "GIT_NO_LAZY_FETCH=1", "GIT_TERMINAL_PROMPT=0", "git",
            "--no-pager", "--no-replace-objects", "--no-optional-locks",
            "-C", str(root), "--literal-pathspecs", "log",
            "--no-notes", "--no-show-signature", "--no-color",
        ]
        range_args = [f"--skip={offset}", f"--max-count={limit + 1}", "--", relative]
        rows, truncated = _read_rows([*argv, "--format=%H%x09%aI%x09%an%x09%s", *range_args])
        page_limit = limit
        page_truncated = truncated
        if truncated and not rows:
            # One oversized record cannot make progress with the normal format.
            # Return just that commit with compact metadata and check for a successor.
            short_range = [f"--skip={offset}", "--max-count=2", "--", relative]
            rows, truncated = _read_rows([
                *argv, "--format=%H%x09%aI%x09%x09[metadata omitted: exceeds byte limit]", *short_range,
            ])
            page_limit = 1
        page = rows[:page_limit]
        has_more = truncated or len(rows) > page_limit
        candidate = offset + len(page)
        can_continue = has_more and bool(page) and candidate <= MAX_OFFSET
        return {
            "commits": [row.decode("utf-8", errors="replace") for row in page],
            "format": "commit_id TAB authored_at TAB author TAB subject",
            "next_offset": candidate if can_continue else None,
            "truncated": page_truncated or truncated or (has_more and not can_continue),
        }

    return git_log


def _read_rows(argv: list[str]) -> tuple[list[bytes], bool]:
    code, output, stderr, truncated = capture_bounded(
        argv, ToolLimits.GIT_LOG_MAX_BYTES, ToolLimits.GIT_TIMEOUT_SECONDS,
    )
    if (code and not truncated) or (truncated and stderr):
        detail = stderr.decode("utf-8", errors="replace")[:ToolLimits.GIT_LOG_ERROR_CHARS]
        raise ToolError("command_failed", detail or "could not read Git history")
    rows = output.split(b"\n")
    if truncated or rows[-1] == b"":
        rows.pop()  # Drop the incomplete record (or the empty tail after a newline).
    return rows, truncated
