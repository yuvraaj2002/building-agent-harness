"""Skill metadata and loading limits."""

from dataclasses import dataclass
from pathlib import Path
from harness.enums import SkillScope, SkillSource

MAX_SKILL_BYTES = 50_000
DEFAULT_MAX_SKILL_DESCRIPTION_CHARS = 160
DEFAULT_MAX_SKILL_CATALOG_CHARS = 4_000
MIN_SKILL_DESCRIPTION_CHARS = 40
MIN_SKILL_CATALOG_CHARS = 200
DEFAULT_SKILL_SOURCES: tuple[SkillSource, ...] = (
    SkillSource.AGENTS,
    SkillSource.CLAUDE,
    SkillSource.CODEX,
)


@dataclass(frozen=True)
class Skill:
    name: str
    description: str
    path: Path
    scope: SkillScope
    root: Path
    source: SkillSource = SkillSource.AGENTS
    disable_model_invocation: bool = False
    user_invocable: bool = True
