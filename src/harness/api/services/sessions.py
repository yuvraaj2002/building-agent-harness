"""Create sessions and manage their worktree setup."""

from pathlib import Path
from uuid import uuid4

from fastapi import HTTPException

from harness.api.schemas.sessions import CreateSessionRequest
from harness.api.store import SessionStore
from harness.types import Session
from harness.workspaces.manager import create_worktree, remove_worktree, workspace_root


def create_session(body: CreateSessionRequest, store: SessionStore) -> Session:
    assert body.provider is not None
    session_id = str(uuid4())
    destination = None
    source = None
    if body.repo is not None:
        assert body.baseline_sha is not None
        destination = workspace_root(store.data_root) / session_id
        source = create_worktree(body.repo, body.baseline_sha, body.exclude_local_changes, destination)
    try:
        return store.create(
            session_id=session_id, model=body.model, provider=body.provider,
            workspace=str(destination) if destination is not None else None,
            source_repo=source, baseline_sha=body.baseline_sha,
        )
    except Exception:
        try:
            if source is not None and destination is not None:
                remove_worktree(Path(source), destination)
        except Exception as cleanup_error:
            raise HTTPException(500, "Session creation failed and resource cleanup failed.") from cleanup_error
        raise
