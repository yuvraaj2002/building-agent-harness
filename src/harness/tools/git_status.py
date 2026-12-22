import shutil
from collections.abc import Callable
from pathlib import Path

from fastapi import HTTPException

from harness.tools.tool_limits import ToolLimits
from harness.workspaces.paths import Workspace
from harness.types.tool_result import ToolError
from harness.workspaces.git import GitClient

MAX_ENTRIES = ToolLimits.GIT_STATUS_MAX_ENTRIES
MAX_PATH_BYTES = ToolLimits.GIT_STATUS_MAX_PATH_BYTES

GIT_STATUS_PARAMETERS: dict[str, object] = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "offset": {
            "type": "integer", "minimum": 0, "maximum": ToolLimits.GIT_MAX_BYTE_OFFSET,
            "description": "Use next_offset from the previous page with the same path and unchanged working tree.",
        },
        "limit": {
            "type": "integer", "minimum": 1, "maximum": MAX_ENTRIES,
            "description": f"Maximum change records per page (default {MAX_ENTRIES}).",
        },
        "path": {
            "type": "string",
            "minLength": 1,
            "maxLength": ToolLimits.PATH_CHARS,
            "description": "Workspace-relative file or directory. Defaults to '.'.",
        },
    },
    "required": [],
}


def make_git_status(workspace: Path) -> Callable[..., dict[str, object]]:
    """Report bounded, workspace-relative working tree changes."""
    paths = Workspace(workspace)
    root = paths.root
    git = GitClient(root)

    def git_status(path: str = ".", offset: int = 0, limit: int = MAX_ENTRIES) -> dict[str, object]:
        target = paths.resolve(path)
        if shutil.which("git") is None:
            raise ToolError("dependency_missing", "git executable not found on PATH")

        try:
            if not git.is_work_tree():
                raise ToolError("not_git_repository", "workspace is not a Git work tree")
            prefix = git.run("rev-parse", "--show-prefix").removesuffix(b"\n")
            # Porcelain paths are repository-relative even when invoked from a subdirectory.
            output, more = git.run_page(
                "--literal-pathspecs", "status", "--porcelain=v1", "-z",
                "--untracked-files=all", "--ignore-submodules=dirty", "--",
                target.relative_to(root).as_posix(), offset=offset, limit=ToolLimits.GIT_STATUS_CAPTURE_BYTES,
            )
        except HTTPException as exc:
            if exc.status_code == 408:
                code = "timeout"
            elif exc.status_code == 503:
                code = "dependency_missing"
            else:
                code = "command_failed"
            raise ToolError(code, str(exc.detail)) from exc

        return _status_page(output, prefix, offset, limit, more)

    return git_status


def _status_page(output: bytes, prefix: bytes, offset: int, limit: int, more: bool) -> dict[str, object]:
    staged: list[str] = []
    unstaged: list[str] = []
    untracked: list[str] = []
    count = cursor = path_bytes = 0
    while cursor < len(output):
        end = output.find(b"\0", cursor)
        if end == -1:
            break
        record = output[cursor:end]
        if len(record) < 4 or record[2:3] != b" ":
            raise ToolError("invalid_arguments", "invalid git_status offset; use the returned next_offset")
        status, name = record[:2], record[3:]
        if b"R" in status or b"C" in status:
            end = output.find(b"\0", end + 1)  # Renames/copies also emit the source name.
            if end == -1:
                break
        if name.startswith(prefix):
            relative_bytes = name[len(prefix):]
            if count == limit or path_bytes + len(relative_bytes) > MAX_PATH_BYTES:
                break
            count += 1
            path_bytes += len(relative_bytes)
            relative = relative_bytes.decode("utf-8", errors="replace")
            if status == b"??":
                untracked.append(relative)
            else:
                if status[:1] != b" ":
                    staged.append(relative)
                if status[1:] != b" ":
                    unstaged.append(relative)
        cursor = end + 1

    truncated = more or cursor < len(output)
    candidate = offset + cursor
    return {
        "staged": staged, "unstaged": unstaged, "untracked": untracked,
        "truncated": truncated,
        "next_offset": candidate if truncated and cursor and candidate <= ToolLimits.GIT_MAX_BYTE_OFFSET else None,
    }
