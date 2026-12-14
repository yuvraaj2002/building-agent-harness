"""Discover and validate skill metadata in a local skills directory."""

from pathlib import Path
from typing import cast

import yaml
from skills_ref.validator import validate_metadata

from harness.skills.skills_config import Skill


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
            errors = validate_metadata(metadata, directory)
        except (ValueError, yaml.YAMLError) as exc:
            raise ValueError(f"{path}: {exc}") from exc
        if errors:
            raise ValueError(f"{path}: {', '.join(errors)}")
        # The reference validator normalizes names before comparing them.
        if metadata["name"] != directory.name or not directory.name.isascii():
            raise ValueError(f"{path}: invalid skill name or directory name mismatch")
        description = cast(str, metadata["description"]).strip()
        skills[directory.name] = Skill(directory.name, description, path)
    return skills


def _read_frontmatter(path: Path) -> dict[str, object]:
    """Parse the YAML block at the start of SKILL.md."""
    with path.open(encoding="utf-8") as file:
        if file.readline().rstrip("\n") != "---":
            raise ValueError("expected YAML frontmatter at the start of the file")
        lines = []
        for line in file:
            if line.rstrip("\n") == "---":
                metadata = yaml.safe_load("".join(lines))
                if not isinstance(metadata, dict):
                    raise ValueError("frontmatter must be a YAML mapping")
                if any(not isinstance(key, str) for key in metadata):
                    raise ValueError("frontmatter field names must be strings")
                return metadata
            lines.append(line)
    raise ValueError("missing closing frontmatter delimiter")
