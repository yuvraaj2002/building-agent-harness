"""Overflow discovery tool for searching model-invocable skills."""

from collections.abc import Callable, Collection, Sequence
import re
from typing import Protocol

from harness.skills.registry import SkillRegistry
from harness.skills.skills_config import Skill
from harness.types.tool_result import ToolError

_TOKEN_RE = re.compile(r"[^\W_]+")
RRF_K = 60


class _SkillEmbeddingIndex(Protocol):
    def rank_skills(
        self,
        query: str,
        skills: Sequence[Skill],
        *,
        min_similarity: float = 0.25,
    ) -> dict[str, int]: ...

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
    embedding_index: _SkillEmbeddingIndex | None = None,
) -> Callable[..., dict[str, object]]:
    """Create the search_skills tool handler bound to a discovered SkillRegistry."""
    catalog_set = frozenset(catalog_names)

    def search_skills(query: str, limit: int = 10) -> dict[str, object]:
        normalized_query = query.strip().lower()
        if not normalized_query:
            raise ToolError("invalid_arguments", "query must not be blank")

        bounded_limit = max(1, min(limit, 25))
        query_tokens = tuple(dict.fromkeys(_tokenize(normalized_query)))

        candidates = [
            skill for skill in registry._skills.values()
            if not skill.disable_model_invocation
        ]
        discovery_idx = {skill.name: idx for idx, skill in enumerate(candidates)}
        skill_by_name = {skill.name: skill for skill in candidates}

        lexical_scored: list[tuple[int, int, Skill]] = []
        for idx, skill in enumerate(candidates):
            score = _score_skill(skill, normalized_query, query_tokens)
            if score > 0:
                lexical_scored.append((score, idx, skill))

        lexical_scored.sort(key=lambda item: (-item[0], item[1]))
        lexical_ranks: dict[str, int] = {
            skill.name: rank
            for rank, (_, _, skill) in enumerate(lexical_scored, start=1)
        }

        semantic_ranks = (
            embedding_index.rank_skills(normalized_query, candidates)
            if embedding_index is not None
            else {}
        )

        if semantic_ranks:
            candidate_names = [
                name for name in (lexical_ranks.keys() | semantic_ranks.keys())
                if name in skill_by_name
            ]
            fused: list[tuple[float, float, int, Skill]] = []
            for name in candidate_names:
                lex_rank = lexical_ranks.get(name)
                sem_rank = semantic_ranks.get(name)
                rrf_score = (
                    (1.0 / (RRF_K + lex_rank) if lex_rank is not None else 0.0)
                    + (1.0 / (RRF_K + sem_rank) if sem_rank is not None else 0.0)
                )
                fused.append((
                    -rrf_score,
                    float(lex_rank) if lex_rank is not None else float("inf"),
                    discovery_idx[name],
                    skill_by_name[name],
                ))
            fused.sort(key=lambda item: (item[0], item[1], item[2]))
            matches = [item[3] for item in fused]
            search_mode = "hybrid"
        else:
            matches = [skill for _, _, skill in lexical_scored]
            search_mode = "keyword"

        return {
            "query": query,
            "search_mode": search_mode,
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
