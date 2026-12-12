"""List the skills configured for the harness."""

from fastapi import APIRouter

from harness.skills import SkillRegistry

router = APIRouter(prefix="/skills", tags=["skills"])


@router.get("")
def list_skills() -> list[dict[str, str]]:
    registry = SkillRegistry.from_environment()
    return registry.list_metadata() if registry is not None else []
