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
    allowed_tools: tuple[str, ...] = ()


@dataclass(frozen=True)
class InvalidSkill:
    name: str
    scope: SkillScope
    source: SkillSource
    reason: str
    size_bytes: int | None = None
    max_bytes: int | None = None

    @property
    def oversized(self) -> bool:
        return (
            self.size_bytes is not None
            and self.max_bytes is not None
            and self.size_bytes > self.max_bytes
        )


@dataclass(frozen=True)
class WorkspaceSkillPreview:
    name: str
    description: str
    source: SkillSource
    overrides_user_skill: bool
