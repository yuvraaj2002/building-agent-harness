"""Read-only repository inspection; does not create an isolated workspace."""

import os
import subprocess
import shutil
from pathlib import Path

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from harness.tools.process import capture_bounded

router = APIRouter(prefix="/workspaces", tags=["workspaces"])


class InspectWorkspaceRequest(BaseModel):
    path: str = Field(min_length=1, max_length=4096)


class WorkspaceInspection(BaseModel):
    path: str
    repository_root: str
    head: str | None
    staged: list[str]
    unstaged: list[str]
    untracked: list[str]
    dirty: bool


def inspect_workspace(path: str) -> WorkspaceInspection:
    try:
        directory = Path(path).expanduser().resolve(strict=True)
    except (OSError, ValueError):
        raise HTTPException(400, "Workspace path does not exist.")
    if not directory.is_dir():
        raise HTTPException(400, "Workspace path must be a directory.")

    if shutil.which("git") is None:
        raise HTTPException(503, "Git is unavailable.")

    def git(*args: str, allow_failure: bool = False) -> bytes:
        # Strip inherited Git overrides so inspection targets the selected folder.
        argv = ["env", *[f"-u{key}" for key in os.environ if key.startswith("GIT_")],
                "git", "--no-optional-locks", "-C", str(directory), *args]
        try:
            code, stdout, _, truncated = capture_bounded(argv, 2_000_000, 10)
        except FileNotFoundError:
            raise HTTPException(503, "Git is unavailable.")
        except subprocess.TimeoutExpired:
            raise HTTPException(408, "Repository inspection timed out.")
        if truncated:
            raise HTTPException(413, "Repository inspection exceeds the output limit.")
        if code and not allow_failure:
            raise HTTPException(400, "Cannot inspect this Git repository. Check Git installation and repository access.")
        return stdout if code == 0 else b""

    root = git("rev-parse", "--show-toplevel").decode(errors="replace").rstrip("\n")
    head = git("rev-parse", "--verify", "HEAD", allow_failure=True).decode().strip() or None
    records = git("status", "--porcelain=v1", "-z", "--untracked-files=all").split(b"\0")
    staged, unstaged, untracked = [], [], []
    index = 0
    while index < len(records):
        record = records[index]
        index += 1
        if not record:
            continue
        status, name = record[:2], record[3:].decode(errors="replace")
        if status == b"??":
            untracked.append(name)
        else:
            if status[0:1] != b" ":
                staged.append(name)
            if status[1:2] != b" ":
                unstaged.append(name)
            if b"R" in status or b"C" in status:
                index += 1  # porcelain -z includes the rename/copy source next
    return WorkspaceInspection(path=str(directory), repository_root=root, head=head,
                               staged=staged, unstaged=unstaged, untracked=untracked,
                               dirty=bool(staged or unstaged or untracked))


@router.post("/inspect", response_model=WorkspaceInspection)
def inspect(body: InspectWorkspaceRequest) -> WorkspaceInspection:
    return inspect_workspace(body.path)
