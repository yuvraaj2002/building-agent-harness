"""Discover Agent Skills from an explicitly supplied local directory."""

import re
from pathlib import Path
from typing import Self

import yaml

from harness.skills.skills_config import MAX_SKILL_BYTES, Skill as Skill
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
            directory = root / "skills"
            if not directory.is_dir():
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
        path = skill.path.resolve(strict=True)
        if not path.is_relative_to(self._root):
            raise ToolError("path_outside_workspace", f"skill file escapes the skills root: {name}")
        if not path.is_file():
            raise ToolError("wrong_path_type", f"skill path must be a regular file: {name}")
        with path.open("rb") as file:
            data = file.read(MAX_SKILL_BYTES + 1)
        if len(data) > MAX_SKILL_BYTES:
            raise ToolError("invalid_arguments", f"skill file exceeds {MAX_SKILL_BYTES} bytes: {name}")
        text = data.decode("utf-8").replace("\r\n", "\n")
        opening, _, remainder = text.partition("\n")
        _, delimiter, instructions = (remainder + "\n").partition("\n---\n")
        if opening != "---" or not delimiter:
            raise ToolError("invalid_arguments", f"invalid skill frontmatter: {name}")
        return instructions.strip()


def discover_skills(root: Path) -> dict[str, Skill]:
    """Index skill metadata by name. Invalid skill files raise with their path."""
    root = root.resolve(strict=True)
    skills: dict[str, Skill] = {}
    for directory in sorted(root.iterdir()):
        path = directory / "SKILL.md"
        if not path.is_file():
            continue
        if not path.resolve().is_relative_to(root):
            raise ValueError(f"{path}: skill file escapes the skills root")
        try:
            metadata = _read_frontmatter(path)
        except (ValueError, yaml.YAMLError) as exc:
            raise ValueError(f"{path}: {exc}") from exc
        name = metadata.get("name")
        description = metadata.get("description")
        if (
            name != directory.name
            or len(directory.name) > 64
            or not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", directory.name)
        ):
            raise ValueError(f"{path}: invalid skill name or directory name mismatch")
        if not isinstance(description, str) or not 1 <= len(description.strip()) <= 1024:
            raise ValueError(f"{path}: description must contain 1–1024 characters")
        skills[directory.name] = Skill(directory.name, description.strip(), path)
    return skills

# Loading the meatadata from the SKILL.md file. The frontmatter is expected to be in YAML format and is delimited by '---' at the start and end. The function reads the file, checks for the frontmatter, and returns it as a dictionary. If the frontmatter is missing or not in the correct format, it raises a ValueError.
def _read_frontmatter(path: Path) -> dict[object, object]:
    with path.open(encoding="utf-8") as file:
        if file.readline().rstrip("\n") != "---":
            raise ValueError("expected YAML frontmatter at the start of the file")
        lines = []
        for line in file:
            if line.rstrip("\n") == "---":
                metadata = yaml.safe_load("".join(lines))
                if not isinstance(metadata, dict):
                    raise ValueError("frontmatter must be a YAML mapping")
                return metadata
            lines.append(line)
    raise ValueError("missing closing frontmatter delimiter")
