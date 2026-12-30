"""Overflow discovery tool for searching model-invocable skills."""

from collections.abc import Callable, Collection
import re

from harness.skills.registry import SkillRegistry
from harness.skills.skills_config import Skill
from harness.types.tool_result import ToolError

_TOKEN_RE = re.compile(r"[^\W_]+")

SEARCH_SKILLS_PARAMETERS: dict[str, object] = {
    "type": "object",
    "properties": {
        "query": {
            "type": "string",
            "minLength": 1,
            "description": "Search query or keywords to match against skill names and descriptions.",
        },
        "limit": {
            "type": "integer",
            "minimum": 1,
            "maximum": 25,
            "default": 10,
            "description": "Maximum number of matching skills to return.",
        },
    },
    "required": ["query"],
    "additionalProperties": False,
}


def _tokenize(text: str) -> list[str]:
    """Split text into lowercase alphanumeric tokens."""
    return _TOKEN_RE.findall(text.lower())


def _score_skill(skill: Skill, normalized_query: str, query_tokens: tuple[str, ...]) -> int:
    """Score a skill against a normalized query; higher is better, 0 means no match."""
    name_lower = skill.name.lower()
    desc_lower = skill.description.lower()

    score = 0
    if name_lower == normalized_query:
        score += 10_000
    elif name_lower.startswith(normalized_query):
        score += 5_000
    elif normalized_query in name_lower:
        score += 3_000

    name_tokens = set(_tokenize(name_lower))
    desc_tokens = set(_tokenize(desc_lower))

    for token in query_tokens:
        if token in name_tokens:
            score += 200
        elif token in name_lower:
            score += 100

    if normalized_query in desc_lower:
        score += 50

    for token in query_tokens:
        if token in desc_tokens:
            score += 10
        elif token in desc_lower:
            score += 5

    return score


def make_search_skills(
    registry: SkillRegistry,
    *,
    catalog_names: Collection[str] = (),
) -> Callable[..., dict[str, object]]:
    """Create the search_skills tool handler bound to a discovered SkillRegistry."""
    catalog_set = frozenset(catalog_names)

    def search_skills(query: str, limit: int = 10) -> dict[str, object]:
        normalized_query = query.strip().lower()
        if not normalized_query:
            raise ToolError("invalid_arguments", "query must not be blank")

        bounded_limit = max(1, min(limit, 25))
        query_tokens = tuple(dict.fromkeys(_tokenize(normalized_query)))

        scored: list[tuple[int, int, Skill]] = []
        for idx, skill in enumerate(registry._skills.values()):
            if skill.disable_model_invocation:
                continue
            score = _score_skill(skill, normalized_query, query_tokens)
            if score > 0:
                scored.append((score, idx, skill))

        scored.sort(key=lambda item: (-item[0], item[1]))
        matches = [skill for _, _, skill in scored]

        return {
            "query": query,
            "total_matches": len(matches),
            "skills": [
                {
                    "name": s.name,
                    "scope": str(s.scope),
                    "source": str(s.source),
                    "description": s.description,
                    "in_catalog": s.name in catalog_set,
                }
                for s in matches[:bounded_limit]
            ],
        }

    return search_skills
