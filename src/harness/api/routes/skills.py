"""List skills from the original project associated with a session."""

from fastapi import APIRouter, Depends, HTTPException

from harness.api.deps import get_session_store
from harness.api.store import SessionStore
from harness.skills import SkillRegistry

router = APIRouter(prefix="/skills", tags=["skills"])


@router.get("")
def list_skills(
    session_id: str,
    store: SessionStore = Depends(get_session_store),
) -> list[dict[str, str]]:
    """List the skills in the session's original project, or return an empty list."""
    session = store.get(session_id)
    if session is None:
        raise HTTPException(404, "session not found")
    registry = SkillRegistry.from_project(session.source_repo or session.workspace)
    return registry.list_metadata() if registry is not None else []
