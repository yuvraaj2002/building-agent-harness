"""Validate workspace directories and report their Git status."""

from pathlib import Path

from fastapi import HTTPException
from pydantic import BaseModel, Field

from harness.workspaces.repository import GitRepository


class WorkspaceInspection(BaseModel):
    path: str
    git_available: bool
    is_git_repo: bool
    repository_root: str | None = None
    branch: str | None = None
    head: str | None = None
    staged: list[str] = Field(default_factory=list)
    unstaged: list[str] = Field(default_factory=list)
    untracked: list[str] = Field(default_factory=list)
    dirty: bool = False


class WorkspaceInspector:
    def __init__(self, path: str | Path) -> None:
        try:
            self.directory = Path(path).expanduser().resolve(strict=True)
        except (OSError, ValueError):
            raise HTTPException(400, "Workspace path does not exist.") from None
        if not self.directory.is_dir():
            raise HTTPException(400, "Workspace path must be a directory.")
        self.git = GitRepository(self.directory)

    def inspect(self) -> WorkspaceInspection:
        available = self.git.available()
        if not self.git.is_work_tree():
            return WorkspaceInspection(path=str(self.directory), git_available=available, is_git_repo=False)

        root = self.git.run("rev-parse", "--show-toplevel").decode(errors="replace").rstrip("\n")
        head = self.git.run("rev-parse", "--verify", "HEAD", allow_failure=True).decode().strip() or None
        branch = self.git.run("symbolic-ref", "--quiet", "--short", "HEAD", allow_failure=True).decode().strip() or None
        records = self.git.run("status", "--porcelain=v1", "-z", "--untracked-files=all").split(b"\0")
        staged, unstaged, untracked = [], [], []
        records_iter = iter(records)
        for record in records_iter:
            if not record:
                continue
            status, name = record[:2], record[3:].decode(errors="replace")
            if status == b"??":
                untracked.append(name)
                continue
            if status[:1] != b" ":
                staged.append(name)
            if status[1:2] != b" ":
                unstaged.append(name)
            if b"R" in status or b"C" in status:
                next(records_iter, None)  # Skip the source path in porcelain -z output.
        return WorkspaceInspection(
            path=str(self.directory), git_available=True, is_git_repo=True,
            repository_root=root, branch=branch, head=head,
            staged=staged, unstaged=unstaged, untracked=untracked,
            dirty=bool(staged or unstaged or untracked),
        )
