"""Discover Agent Skills from an explicitly supplied local directory."""

import re
from dataclasses import dataclass
from pathlib import Path

import yaml


@dataclass(frozen=True)
class Skill:
    name: str
    description: str
    path: Path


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
