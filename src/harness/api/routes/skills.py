"""List user and active workspace skills associated with a session."""

from fastapi import APIRouter, Depends, HTTPException

from harness.api.deps import get_session_store
from harness.api.store import SessionRepository
from harness.settings.session import SessionSettingsStore
from harness.settings.workspace import WorkspaceSettings, WorkspaceSettingsStore
from harness.skills import SkillRegistry, build_skill_catalog
from harness.skills.embeddings import fastembed_available, get_embedding_index
from harness.skills.skills_config import Skill

router = APIRouter(prefix="/skills", tags=["skills"])


def _serialize_shadows(registry: SkillRegistry, name: str) -> list[dict[str, str]]:
    return [
        {"scope": shadowed.scope, "source": shadowed.source}
        for shadowed in registry.shadows_for(name)
    ]


def _discover_session_skills(
    session_id: str,
    store: SessionRepository,
) -> tuple[WorkspaceSettings, SkillRegistry, dict[str, Skill]]:
    session = store.get(session_id)
    if session is None:
        raise HTTPException(404, "session not found")

    transcript = store.open_transcript(session_id)
    overrides = SessionSettingsStore(store.data_root).load(transcript)
    defaults = (
        WorkspaceSettingsStore(store.data_root).load(session.workspace)
        if session.workspace
        else WorkspaceSettings()
    )
    effective = overrides.effective(defaults)

    registry = SkillRegistry()
    disabled_set = {
        (entry.name, entry.scope, entry.source)
        for entry in effective.disabled_skills
    }
    skills = registry.discover_skills(
        session.workspace,
        sources=effective.skill_sources,
        disabled_skills=disabled_set,
        include_workspace_skills=(effective.trust_workspace_skills is True),
    )
    return effective, registry, skills


@router.get("/search-status")
def get_skill_search_status(
    session_id: str,
    store: SessionRepository = Depends(get_session_store),
) -> dict[str, int | str | bool]:
    """Return skill search mode, embedding index progress, and catalog truncation counts."""
    effective, _, skills = _discover_session_skills(session_id, store)
    invocable_skills = [skill for skill in skills.values() if not skill.disable_model_invocation]
    catalog = build_skill_catalog(
        invocable_skills,
        max_description_chars=effective.max_skill_description_chars,
        max_catalog_chars=effective.max_skill_catalog_chars,
    )
    status = get_embedding_index(store.data_root).status_for(invocable_skills)
    return {
        "search_mode": effective.skill_search_mode,
        "model_id": status["model_id"],
        "fastembed_available": fastembed_available(),
        "total_model_invocable": len(invocable_skills),
        "indexed_count": status["indexed_count"],
        "pending_count": status["pending_count"],
        "catalog_count": len(catalog.entries),
        "omitted_count": len(catalog.omitted),
    }


@router.get("")
def list_skills(
    session_id: str,
    include_disabled: bool = False,
    store: SessionRepository = Depends(get_session_store),
) -> list[dict[str, object]]:
    """List user and active workspace skills."""
    _, registry, skills = _discover_session_skills(session_id, store)
    if include_disabled:
        active_items: list[dict[str, object]] = [
            {
                "name": skill.name,
                "description": skill.description,
                "scope": skill.scope,
                "source": skill.source,
                "disabled": False,
                "shadows": _serialize_shadows(registry, skill.name),
            }
            for skill in skills.values()
        ]
        disabled_items: list[dict[str, object]] = [
            {
                "name": skill.name,
                "description": skill.description,
                "scope": skill.scope,
                "source": skill.source,
                "disabled": True,
                "shadows": [],
            }
            for skill in registry.disabled_skills
        ]
        invalid_items: list[dict[str, object]] = [
            {
                "name": entry.name,
                "description": "",
                "scope": entry.scope,
                "source": entry.source,
                "disabled": False,
                "shadows": [],
                "invalid": True,
                "oversized": entry.oversized,
                "reason": entry.reason,
                "size_bytes": entry.size_bytes,
                "max_bytes": entry.max_bytes,
            }
            for entry in registry.invalid_skills
        ]
        return [*active_items, *disabled_items, *invalid_items]

    return [
        {
            "name": skill.name,
            "description": skill.description,
            "scope": skill.scope,
            "source": skill.source,
            "shadows": _serialize_shadows(registry, skill.name),
        }
        for skill in skills.values()
        if skill.user_invocable
    ]
