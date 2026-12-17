"""Create direct sessions or explicitly requested isolated worktrees."""

from pathlib import Path
from uuid import uuid4

from fastapi import HTTPException

from harness.api.schemas.sessions import CreateSessionRequest
from harness.api.store import SessionStore
from harness.types import Session
from harness.workspaces.inspection import WorkspaceInspector
from harness.workspaces.manager import WorktreeManager


def create_session(body: CreateSessionRequest, store: SessionStore) -> Session:
    assert body.provider is not None
    session_id = str(uuid4())
    destination = None
    source = None
    worktrees = WorktreeManager(store.data_root)
    if body.repo is not None:
        if body.baseline_sha is None:
            destination = WorkspaceInspector(body.repo).directory
        else:
            destination = worktrees.destination(session_id)
            source = worktrees.create(body.repo, body.baseline_sha, body.exclude_local_changes, destination)
    try:
        return store.create(
            session_id=session_id, model=body.model, provider=body.provider,
            workspace=str(destination) if destination is not None else None,
            source_repo=source, baseline_sha=body.baseline_sha,
        )
    except Exception:
        try:
            if source is not None and destination is not None:
                worktrees.remove(Path(source), destination)
        except Exception as cleanup_error:
            raise HTTPException(500, "Session creation failed and resource cleanup failed.") from cleanup_error
        raise
