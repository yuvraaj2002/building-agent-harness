"""Level-1 skill catalog formatting and character budgeting."""

from collections.abc import Iterable
from dataclasses import dataclass

from harness.skills.skills_config import (
    DEFAULT_MAX_SKILL_CATALOG_CHARS,
    DEFAULT_MAX_SKILL_DESCRIPTION_CHARS,
    Skill,
)


def truncate_skill_description(description: str, max_chars: int) -> str:
    """Normalize whitespace and truncate a skill description to at most max_chars."""
    if max_chars <= 0:
        return ""
    text = " ".join(description.split())
    if len(text) <= max_chars:
        return text
    if max_chars <= 3:
        return text[:max_chars]

    limit = max_chars - 3
    prefix = text[:limit]
    half = limit // 2

    # Prefer a sentence boundary in the latter half of the available budget.
    best_sentence_end = -1
    for i in range(limit - 1, half - 1, -1):
        if prefix[i] in ".!?" and (i + 1 == limit and text[limit] == " " or i + 1 < limit and prefix[i + 1] == " "):
            best_sentence_end = i + 1
            break

    if best_sentence_end != -1:
        cut = prefix[:best_sentence_end].rstrip()
        if cut.endswith("."):
            cut = cut[:-1]
        return f"{cut}..."

    # Fall back to a word boundary (checking one char past limit in case limit lands on a space).
    word_end = text[: limit + 1].rfind(" ")
    if word_end > 0:
        cut = text[:word_end].rstrip()
        return f"{cut}..."

    # Hard cut if no word boundary exists.
    return f"{prefix.rstrip()}..."


@dataclass(frozen=True)
class CatalogEntry:
    """A single budgeted Level-1 skill catalog entry."""

    name: str
    description: str
    scope: str

    def format_catalog_line(self) -> str:
        """Render this entry as a single catalog bullet line."""
        return f"- {self.name} ({self.scope}): {self.description}"


@dataclass(frozen=True)
class SkillCatalogResult:
    """Result of building a character-budgeted Level-1 skill catalog."""

    entries: tuple[CatalogEntry, ...]
    omitted: tuple[Skill, ...]
    total_available: int
    total_chars: int

    def format_catalog(self) -> str:
        """Render all included catalog entries as newline-separated lines."""
        return "\n".join(entry.format_catalog_line() for entry in self.entries)


def build_skill_catalog(
    skills: Iterable[Skill],
    *,
    max_description_chars: int = DEFAULT_MAX_SKILL_DESCRIPTION_CHARS,
    max_catalog_chars: int = DEFAULT_MAX_SKILL_CATALOG_CHARS,
) -> SkillCatalogResult:
    """Build a character-budgeted Level-1 catalog of model-invocable skills."""
    invocable = [skill for skill in skills if not skill.disable_model_invocation]
    entries: list[CatalogEntry] = []
    omitted: list[Skill] = []
    total_chars = 0
    budget_exceeded = False

    for skill in invocable:
        if budget_exceeded:
            omitted.append(skill)
            continue

        desc = truncate_skill_description(skill.description, max_description_chars)
        entry = CatalogEntry(name=skill.name, description=desc, scope=str(skill.scope))
        line_len = len(entry.format_catalog_line())
        added_len = (1 if entries else 0) + line_len

        if not entries or total_chars + added_len <= max_catalog_chars:
            entries.append(entry)
            total_chars += added_len
        else:
            budget_exceeded = True
            omitted.append(skill)

    return SkillCatalogResult(
        entries=tuple(entries),
        omitted=tuple(omitted),
        total_available=len(invocable),
        total_chars=total_chars,
    )
