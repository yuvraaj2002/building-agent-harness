"""Skill metadata and loading limits."""

from dataclasses import dataclass
from pathlib import Path

MAX_SKILL_BYTES = 50_000


@dataclass(frozen=True)
class Skill:
    name: str
    description: str
    path: Path
