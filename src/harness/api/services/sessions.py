"""Create direct sessions bound to an inspected workspace."""

from uuid import uuid4

from harness.api.schemas.sessions import CreateSessionRequest
from harness.api.store import SessionStore
from harness.types import Session
from harness.workspaces.inspection import WorkspaceInspector


class SessionService:
    def create(self, body: CreateSessionRequest, store: SessionStore) -> Session:
        workspace = WorkspaceInspector(body.workspace_path).directory
        return store.create(
            session_id=str(uuid4()),
            model=body.model,
            provider=body.provider,
            workspace=str(workspace),
        )
