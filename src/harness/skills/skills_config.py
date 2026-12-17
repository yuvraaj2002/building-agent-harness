"""Skill metadata and loading limits."""

from dataclasses import dataclass
from pathlib import Path
from harness.enums import SkillScope, SkillSource

MAX_SKILL_BYTES = 50_000


@dataclass(frozen=True)
class Skill:
    name: str
    description: str
    path: Path
    scope: SkillScope
    root: Path
    source: SkillSource = SkillSource.AGENTS
