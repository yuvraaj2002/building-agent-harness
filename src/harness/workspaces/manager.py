"""Manage explicitly requested isolated worktrees."""

import os
from pathlib import Path

from fastapi import HTTPException

from harness.workspaces.inspection import WorkspaceInspector
from harness.workspaces.repository import GitRepository


class WorktreeManager:
    def __init__(self, data_root: Path) -> None:
        self.root = Path(os.environ.get("HARNESS_WORKSPACE_ROOT", str(data_root / "worktrees"))).expanduser().resolve()

    def destination(self, session_id: str) -> Path:
        return self.root / session_id

    def create(self, repo: str, sha: str, exclude_local_changes: bool, destination: Path) -> str:
        inspection = WorkspaceInspector(repo).inspect()
        if not inspection.is_git_repo or inspection.repository_root is None:
            raise HTTPException(400, "An isolated worktree requires a Git repository.")
        source = Path(inspection.repository_root)
        git = GitRepository(source)
        if inspection.head is None:
            raise HTTPException(409, "Repository has no commits. Create an initial commit first.")
        if git.run("cat-file", "-t", sha, allow_failure=True).strip() != b"commit":
            raise HTTPException(400, "baseline_sha must identify a commit available in this repository.")
        if inspection.dirty and not exclude_local_changes:
            raise HTTPException(409, {
                "error": "local_changes_require_confirmation",
                "message": "Local changes exist. Inspect again and confirm their exclusion before starting.",
            })
        destination.parent.mkdir(parents=True, exist_ok=True)
        if destination.exists():
            raise HTTPException(409, "Session workspace already exists.")

        try:
            git.run("worktree", "add", "--detach", str(destination), sha)
        except Exception:
            if destination.exists():
                try:
                    self.remove(source, destination)
                except Exception as cleanup_error:
                    raise HTTPException(
                        500, f"Worktree creation failed and cleanup failed at {destination}.",
                    ) from cleanup_error
            raise
        return str(source)

    @staticmethod
    def remove(source: Path, workspace: Path) -> None:
        """Roll back a newly created, unpublished worktree."""
        GitRepository(source).run("worktree", "remove", "--force", str(workspace))
