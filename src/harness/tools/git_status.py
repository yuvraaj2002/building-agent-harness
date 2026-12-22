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
    git = GitClient(root).run

    def git_status(path: str = ".") -> dict[str, object]:
        target = paths.resolve(path)
        if shutil.which("git") is None:
            raise ToolError("dependency_missing", "git executable not found on PATH")

        try:
            if git("rev-parse", "--is-inside-work-tree", allow_failure=True).strip() != b"true":
                raise ToolError("not_git_repository", "workspace is not a Git work tree")
            prefix = git("rev-parse", "--show-prefix").removesuffix(b"\n")
            # Porcelain paths are repository-relative even when invoked from a subdirectory.
            output = git(
                "--literal-pathspecs", "status", "--porcelain=v1", "-z",
                "--untracked-files=all", "--ignore-submodules=dirty", "--",
                target.relative_to(root).as_posix(),
            )
        except HTTPException as exc:
            if exc.status_code == 408:
                code = "timeout"
            elif exc.status_code == 503:
                code = "dependency_missing"
            else:
                code = "command_failed"
            raise ToolError(code, str(exc.detail)) from exc

        staged: list[str] = []
        unstaged: list[str] = []
        untracked: list[str] = []
        records = iter(output.split(b"\0"))
        count = 0
        path_bytes = 0
        truncated = False
        for record in records:
            if not record:
                continue
            status, name = record[:2], record[3:]
            if b"R" in status or b"C" in status:
                next(records, None)
            if not name.startswith(prefix):
                continue
            relative_bytes = name[len(prefix):]
            path_bytes += len(relative_bytes)
            if count == MAX_ENTRIES or path_bytes > MAX_PATH_BYTES:
                truncated = True
                break
            count += 1
            relative = relative_bytes.decode("utf-8", errors="replace")
            if status == b"??":
                untracked.append(relative)
            else:
                if status[:1] != b" ":
                    staged.append(relative)
                if status[1:] != b" ":
                    unstaged.append(relative)

        return {"staged": staged, "unstaged": unstaged, "untracked": untracked, "truncated": truncated}

    return git_status
