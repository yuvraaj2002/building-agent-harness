"""Index skills and look up metadata or instructions by name."""

from pathlib import Path
import logging
from typing import cast

import yaml
from skills_ref.validator import validate_metadata

from harness.skills.skills_config import MAX_SKILL_BYTES, Skill, SkillScope, SkillSource
from harness.types.tool_result import ToolError

CLAUDE_FRONTMATTER_FIELDS = frozenset({
    "disable-model-invocation", "user-invocable", "argument-hint", "context",
    "agent", "model", "hooks", "effort", "shell",
})
logger = logging.getLogger(__name__)


class SkillRegistry:
    def __init__(self) -> None:
        self._skills: dict[str, Skill] = {}

    def discover_skills(self, workspace: str | Path | None) -> dict[str, Skill]:
        """Discover skills in precedence order, keeping the first name found."""
        skills: dict[str, Skill] = {}
        scopes: list[tuple[Path, SkillScope]] = []
        if workspace is not None:
            root = Path(workspace).expanduser().resolve()
            if root.is_dir():
                scopes.append((root, SkillScope.WORKSPACE))
        scopes.append((Path.home().resolve(), SkillScope.USER))
        sources: tuple[tuple[str, SkillSource], ...] = (
            (".agents", SkillSource.AGENTS), (".claude", SkillSource.CLAUDE), (".codex", SkillSource.CODEX),
        )
        for root, scope in scopes:
            for folder, source in sources:
                directory = root / folder / "skills"
                if not directory.exists():
                    continue
                if not directory.resolve(strict=True).is_relative_to(root):
                    label = "project root" if scope == "workspace" else "user home"
                    raise ValueError(f"skills directory escapes the {label}")
                for name, skill in self._scan_directory(
                    directory, scope=scope, source=source, skip_invalid=True,
                ).items():
                    skills.setdefault(name, skill)
        self._skills = skills
        return skills

    def _scan_directory(
        self, root: Path, *, scope: SkillScope, source: SkillSource = SkillSource.AGENTS,
        skip_invalid: bool = False,
    ) -> dict[str, Skill]:
        root = root.resolve(strict=True)
        skills: dict[str, Skill] = {}
        for directory in sorted(root.iterdir()):
            path = directory / "SKILL.md"
            if not path.is_file():
                continue
            try:
                if not path.resolve().is_relative_to(root):
                    raise ValueError(f"{path}: skill file escapes the skills root")
                metadata = self._read_frontmatter(path)
                # Claude extensions can also appear in shared .agents skills.
                standard_metadata = {
                    key: value for key, value in metadata.items()
                    if key not in CLAUDE_FRONTMATTER_FIELDS
                }
                errors = validate_metadata(standard_metadata, directory)
                if errors:
                    raise ValueError(", ".join(errors))
                if metadata["name"] != directory.name or not directory.name.isascii():
                    raise ValueError("invalid skill name or directory name mismatch")
                description = cast(str, metadata["description"]).strip()
            except (ValueError, OSError, yaml.YAMLError) as exc:
                if skip_invalid:
                    logger.warning("Skipping invalid skill %s: %s", path, exc)
                    continue
                raise ValueError(f"{path}: {exc}") from exc
            skills[directory.name] = Skill(directory.name, description, path, scope, root, source)
        return skills

    @staticmethod
    def _read_frontmatter(path: Path) -> dict[str, object]:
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

    def load_skill_instructions(self, name: str) -> str:
        skill = self._skills.get(name)
        if skill is None:
            raise ToolError("not_found", f"unknown skill: {name}")
        path = skill.path.resolve(strict=True)
        if not path.is_relative_to(skill.root):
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
