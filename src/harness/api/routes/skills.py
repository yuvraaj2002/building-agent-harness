"""List user and active workspace skills associated with a session."""

from fastapi import APIRouter, Depends, HTTPException

from harness.api.deps import get_session_store
from harness.api.store import SessionRepository
from harness.skills import SkillRegistry

router = APIRouter(prefix="/skills", tags=["skills"])


@router.get("")
def list_skills(
    session_id: str,
    store: SessionRepository = Depends(get_session_store),
) -> list[dict[str, str]]:
    """List user and active workspace skills."""
    # Find the session given the session id
    session = store.get(session_id)
    if session is None:
        raise HTTPException(404, "session not found")

    registry = SkillRegistry()
    skills = registry.discover_skills(session.workspace)
    return [
        {"name": skill.name, "description": skill.description, "scope": skill.scope, "source": skill.source}
        for skill in skills.values()
    ]
