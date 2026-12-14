"""Read instructions from a discovered skill's SKILL.md."""

from pathlib import Path

from harness.skills.skills_config import MAX_SKILL_BYTES, Skill
from harness.types.tool_result import ToolError


def load_skill_instructions(skill: Skill, root: Path) -> str:
    """Read the Markdown body after checking the file path and size."""
    name = skill.name
    path = skill.path.resolve(strict=True)
    if not path.is_relative_to(root):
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
