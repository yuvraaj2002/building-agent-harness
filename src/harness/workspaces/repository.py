"""Bounded Git inspection shared by API and workspace creation."""

import os
import shutil
import subprocess
from pathlib import Path

from fastapi import HTTPException
from pydantic import BaseModel

from harness.tools.process import capture_bounded


class WorkspaceInspection(BaseModel):
    path: str
    repository_root: str
    head: str | None
    staged: list[str]
    unstaged: list[str]
    untracked: list[str]
    dirty: bool


def _run_git(directory: Path, *args: str, allow_failure: bool = False) -> bytes:
    # Strip inherited Git overrides so inspection targets the selected folder.
    argv = ["env", *[f"-u{key}" for key in os.environ if key.startswith("GIT_")],
            "GIT_NO_LAZY_FETCH=1", "GIT_TERMINAL_PROMPT=0", "git", "--no-optional-locks", "-c", "core.hooksPath=/dev/null",
            "-c", "core.fsmonitor=false", "-c", "submodule.recurse=false", "-C", str(directory), *args]
    try:
        code, stdout, _, truncated = capture_bounded(argv, 2_000_000, 10)
    except FileNotFoundError:
        raise HTTPException(503, "Git is unavailable.")
    except subprocess.TimeoutExpired:
        raise HTTPException(408, "Git operation timed out.")
    if truncated:
        raise HTTPException(413, "Git output exceeds the output limit.")
    if code and not allow_failure:
        raise HTTPException(400, "Git operation failed. Check repository access and available disk space.")
    return stdout if code == 0 else b""


def git(directory: Path, *args: str, allow_failure: bool = False) -> bytes:
    # Even status can invoke clean/process filters from repository configuration.
    keys = _run_git(directory, "config", "--name-only", "--get-regexp",
                    r"^filter\..*\.(clean|smudge|process|required)$", allow_failure=True)
    overrides: list[str] = []
    for key in keys.decode().splitlines():
        overrides.extend(["-c", f"{key}={'false' if key.endswith('.required') else ''}"])
    return _run_git(directory, *overrides, *args, allow_failure=allow_failure)


def inspect_workspace(path: str) -> WorkspaceInspection:
    try:
        directory = Path(path).expanduser().resolve(strict=True)
    except (OSError, ValueError):
        raise HTTPException(400, "Workspace path does not exist.")
    if not directory.is_dir():
        raise HTTPException(400, "Workspace path must be a directory.")

    if shutil.which("git") is None:
        raise HTTPException(503, "Git is unavailable.")

    root = git(directory, "rev-parse", "--show-toplevel").decode(errors="replace").rstrip("\n")
    head = git(directory, "rev-parse", "--verify", "HEAD", allow_failure=True).decode().strip() or None
    records = git(directory, "status", "--porcelain=v1", "-z", "--untracked-files=all").split(b"\0")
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

