"""Manage explicitly requested isolated worktrees."""

import os
from pathlib import Path

from fastapi import HTTPException

from harness.workspaces.inspection import WorkspaceInspector
from harness.workspaces.git import GitClient


class WorktreeManager:
    def __init__(self, data_root: Path) -> None:
        self.root = Path(os.environ.get("HARNESS_WORKSPACE_ROOT", str(data_root / "worktrees"))).expanduser().resolve()

    def destination(self, session_id: str) -> Path:
        return self.root / session_id

    def create(self, repo: str, sha: str, exclude_local_changes: bool, destination: Path) -> str:
        inspector = WorkspaceInspector(repo)
        inspection = inspector.inspect()
        if not inspection.is_git_repo:
            raise HTTPException(400, "An isolated worktree requires a Git repository.")
        source = Path(inspector.git.run("rev-parse", "--show-toplevel").decode(errors="replace").rstrip("\n"))
        git = GitClient(source)
        if not git.run("rev-parse", "--verify", "HEAD", allow_failure=True).strip():
            raise HTTPException(409, "Repository has no commits. Create an initial commit first.")
        if git.run("cat-file", "-t", sha, allow_failure=True).strip() != b"commit":
            raise HTTPException(400, "baseline_sha must identify a commit available in this repository.")
        if not exclude_local_changes and git.run("status", "--porcelain=v1", "--untracked-files=all").strip():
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
        GitClient(source).run("worktree", "remove", "--force", str(workspace))
