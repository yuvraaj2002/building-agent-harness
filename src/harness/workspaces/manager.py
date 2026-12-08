"""Create detached session worktrees, preserving the user's source working tree."""

import os
from pathlib import Path

from fastapi import HTTPException

from harness.workspaces.repository import git, inspect_workspace


def workspace_root(db_path: Path) -> Path:
    return Path(os.environ.get("HARNESS_WORKSPACE_ROOT", str(db_path.parent / "workspaces"))).expanduser().resolve()


def remove_worktree(source: Path, workspace: Path) -> None:
    """Rollback only a newly created, unpublished working copy."""
    git(source, "worktree", "remove", "--force", str(workspace))


def create_worktree(repo: str, sha: str, exclude_local_changes: bool, destination: Path) -> str:
    inspection = inspect_workspace(repo)
    source = Path(inspection.repository_root)
    if inspection.head is None:
        raise HTTPException(409, "Repository has no commits. Create an initial commit first.")
    if git(source, "cat-file", "-t", sha, allow_failure=True).strip() != b"commit":
        raise HTTPException(400, "baseline_sha must identify a commit available in this repository.")
    if inspection.dirty and not exclude_local_changes:
        raise HTTPException(409, {
            "error": "local_changes_require_confirmation",
            "message": "Local changes exist. Inspect again and confirm their exclusion before starting.",
        })
    destination.parent.mkdir(parents=True, exist_ok=True)
    if destination.exists():
        raise HTTPException(409, "Session workspace already exists.")

    # The shared Git runner disables hooks, monitors and configured filters.
    try:
        git(source, "worktree", "add", "--detach", str(destination), sha)
    except Exception as error:
        # Git may register or populate a worktree before a checkout error/timeout.
        if destination.exists():
            try:
                remove_worktree(source, destination)
            except Exception as cleanup_error:
                raise HTTPException(500, f"Worktree creation failed and cleanup failed at {destination}.") from cleanup_error
        raise error
    return str(source)
