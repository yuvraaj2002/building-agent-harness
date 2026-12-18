"""Read a bounded page of workspace-scoped commit history."""
import os
from pathlib import Path

from harness.process import capture_bounded
from harness.tools.registry import ToolRegistry
from harness.types.tool_result import ToolError

GIT_LOG_PARAMETERS = {
    "type": "object", "additionalProperties": False,
    "properties": {
        "path": {"type": "string", "minLength": 1, "maxLength": 4096},
        "offset": {"type": "integer", "minimum": 0, "maximum": 10000},
        "limit": {"type": "integer", "minimum": 1, "maximum": 50},
    }, "required": [],
}


def make_git_log(workspace: Path):
    root = workspace.resolve()

    def git_log(path: str = ".", offset: int = 0, limit: int = 20):
        target = ToolRegistry.resolve_in_workspace(root, path)
        relative = target.relative_to(root).as_posix()
        argv = [
            "env", *[f"-u{key}" for key in os.environ if key.startswith("GIT_")],
            "GIT_NO_LAZY_FETCH=1", "GIT_TERMINAL_PROMPT=0", "git",
            "--no-pager", "--no-replace-objects", "--no-optional-locks",
            "-C", str(root), "--literal-pathspecs", "log",
            "--no-notes", "--no-show-signature", "--no-color",
            "--format=%H%x09%aI%x09%an%x09%s",
            f"--skip={offset}", f"--max-count={limit + 1}", "--", relative,
        ]
        code, output, stderr, truncated = capture_bounded(argv, 30_000, 10)
        if code and not truncated:
            raise ToolError("command_failed", stderr.decode("utf-8", errors="replace")[:1000])
        rows = output.decode("utf-8", errors="replace").splitlines()
        return {
            "commits": rows[:limit],
            "format": "commit_id TAB authored_at TAB author TAB subject",
            "next_offset": offset + limit if len(rows) > limit else None,
            "truncated": truncated,
        }

    return git_log
