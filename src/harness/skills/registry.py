"""Index project skills and look up metadata or instructions by name."""

from pathlib import Path
from typing import Self

from harness.skills.discovery import discover_skills
from harness.skills.loader import load_skill_instructions
from harness.types.tool_result import ToolError


class SkillRegistry:
    def __init__(self, root: Path) -> None:
        self._root = root.resolve(strict=True)
        self._skills = discover_skills(self._root)

    @classmethod
    def from_project(cls, project: str | Path | None) -> Self | None:
        if project is None:
            return None
        root = Path(project).expanduser().resolve(strict=True)
        directory = root / ".agents" / "skills"
        if not directory.exists():
            return None
        if not directory.resolve(strict=True).is_relative_to(root):
            raise ValueError("skills directory escapes the project root")
        return cls(directory)

    def list_metadata(self) -> list[dict[str, str]]:
        return [
            {"name": skill.name, "description": skill.description}
            for skill in self._skills.values()
        ]

    def load(self, name: str) -> str:
        skill = self._skills.get(name)
        if skill is None:
            raise ToolError("not_found", f"unknown skill: {name}")
        return load_skill_instructions(skill, self._root)
