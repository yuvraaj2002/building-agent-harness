"""Create direct sessions bound to an inspected workspace."""

from harness.api.schemas.sessions import CreateSessionRequest
from harness.api.store import SessionRepository
from harness.types import Session
from harness.settings.workspace import WorkspaceSettingsStore
from harness.workspaces.inspection import WorkspaceInspector


class SessionCreationService:
    def create(self, body: CreateSessionRequest, store: SessionRepository) -> Session:
        canonical_path = WorkspaceSettingsStore(store.data_root).resolve_by_id(body.workspace_id)
        workspace = WorkspaceInspector(canonical_path).directory
        return store.create(
            model=None,
            provider=None,
            workspace=str(workspace),
        )
