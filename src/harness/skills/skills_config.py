"""Skill metadata and loading limits."""

from dataclasses import dataclass
from pathlib import Path
from typing import Literal

MAX_SKILL_BYTES = 50_000
SkillScope = Literal["user", "workspace"]
SkillSource = Literal["agents", "claude", "codex"]


@dataclass(frozen=True)
class Skill:
    name: str
    description: str
    path: Path
    scope: SkillScope
    root: Path
    source: SkillSource = "agents"
