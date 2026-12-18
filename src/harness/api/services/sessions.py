"""Create direct sessions bound to an inspected workspace."""

from harness.api.schemas.sessions import CreateSessionRequest
from harness.api.store import SessionStore
from harness.types import Session
from harness.workspaces.inspection import WorkspaceInspector


class SessionService:
    def create(self, body: CreateSessionRequest, store: SessionStore) -> Session:
        workspace = WorkspaceInspector(body.workspace_path).directory
        return store.create(
            model=body.model,
            provider=body.provider,
            workspace=str(workspace),
        )
