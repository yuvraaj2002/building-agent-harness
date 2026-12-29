"""Progressive disclosure tool for loading skill instructions and bundled resources."""

from collections.abc import Callable, Collection

from harness.skills.registry import SkillRegistry
from harness.types.tool_result import ToolError

LOAD_SKILL_PARAMETERS: dict[str, object] = {
    "type": "object",
    "properties": {
        "name": {
            "type": "string",
            "minLength": 1,
            "description": "Name of the skill to load from <available_skills>.",
        },
        "resource_path": {
            "type": "string",
            "minLength": 1,
            "description": "Optional relative path to a bundled resource file inside the skill directory.",
        },
    },
    "required": ["name"],
    "additionalProperties": False,
}


def make_load_skill(
    registry: SkillRegistry,
    *,
    already_loaded: Collection[str] = (),
) -> Callable[..., dict[str, object]]:
    """Create the load_skill tool handler bound to a discovered SkillRegistry."""
    loaded_set = frozenset(already_loaded)

    def load_skill(name: str, resource_path: str | None = None) -> dict[str, object]:
        skill = registry._skills.get(name)
        if skill is None:
            raise ToolError("not_found", f"unknown skill: {name}")
        if skill.disable_model_invocation:
            raise ToolError("not_found", f"skill '{name}' is not available for autonomous loading")
        if resource_path:
            return {
                "name": name,
                "resource_path": resource_path,
                "content": registry.load_skill_resource(name, resource_path),
            }
        resources = registry.list_skill_resources(name)
        if name in loaded_set:
            return {
                "name": name,
                "already_loaded": True,
                "instructions": f"Skill '{name}' is already loaded in system context for this turn.",
                "resources": resources,
            }
        instructions = registry.load_skill_instructions(name)
        return {
            "name": name,
            "scope": str(skill.scope),
            "source": str(skill.source),
            "instructions": instructions,
            "resources": resources,
        }

    return load_skill
