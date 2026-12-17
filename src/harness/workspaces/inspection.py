"""Validate a workspace directory and detect Git availability."""

import os
from pathlib import Path

from fastapi import HTTPException
from pydantic import BaseModel

from harness.workspaces.git import GitClient


class WorkspaceInspection(BaseModel):
    path: str
    git_available: bool
    is_git_repo: bool
    branch: str | None = None


class WorkspaceInspector:
    def __init__(self, path: str | Path) -> None:
        try:
            self.directory = Path(path).expanduser().resolve(strict=True)
        except (OSError, ValueError, RuntimeError):
            raise HTTPException(400, "Workspace path does not exist.") from None
        if not self.directory.is_dir():
            raise HTTPException(400, "Workspace path must be a directory.")
        if not os.access(self.directory, os.R_OK | os.W_OK | os.X_OK):
            raise HTTPException(403, "Workspace directory must be readable and writable.")
        self.git = GitClient(self.directory)

    def inspect(self) -> WorkspaceInspection:
        is_git_repo = self.git.is_work_tree()
        return WorkspaceInspection(
            path=str(self.directory),
            git_available=self.git.available(),
            is_git_repo=is_git_repo,
            branch=self.git.current_branch() if is_git_repo else None,
        )
