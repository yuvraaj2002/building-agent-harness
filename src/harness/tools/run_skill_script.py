"""Execute bundled skill scripts inside a sandboxed subprocess."""

from __future__ import annotations

import stat
import sys
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path

from harness.skills.registry import SkillRegistry
from harness.skills.sandbox import SandboxPolicy, SandboxRunner, detect_sandbox_runner
from harness.tools.tool_limits import ToolLimits
from harness.types.tool_result import ToolError

DEFAULT_MAX_BYTES = ToolLimits.CHECK_MAX_BYTES
DEFAULT_TIMEOUT_SECONDS = ToolLimits.CHECK_DEFAULT_TIMEOUT_SECONDS
MAX_TIMEOUT_SECONDS = ToolLimits.CHECK_MAX_TIMEOUT_SECONDS

SUPPORTED_INTERPRETERS: dict[str, tuple[str, ...]] = {
    ".py": (sys.executable,),
    ".sh": ("/bin/sh",),
}


def run_skill_script_parameters() -> dict[str, object]:
    """Return the JSON schema for run_skill_script tool arguments."""
    return {
        "type": "object",
        "additionalProperties": False,
        "properties": {
            "skill_name": {
                "type": "string",
                "minLength": 1,
                "description": "Name of the skill from <available_skills>.",
            },
            "script_path": {
                "type": "string",
                "minLength": 1,
                "description": "Relative path to the script under scripts/, e.g. scripts/migrate.py.",
            },
            "args": {
                "type": "array",
                "items": {"type": "string"},
                "default": [],
                "description": "Optional command-line arguments passed to the script.",
            },
            "timeout_seconds": {
                "type": "integer",
                "minimum": 1,
                "maximum": MAX_TIMEOUT_SECONDS,
                "description": f"Maximum runtime in seconds (default {DEFAULT_TIMEOUT_SECONDS}).",
            },
            "max_bytes": {
                "type": "integer",
                "minimum": 1,
                "maximum": DEFAULT_MAX_BYTES,
                "description": f"Combined output byte cap (default {DEFAULT_MAX_BYTES}).",
            },
        },
        "required": ["skill_name", "script_path"],
    }


RUN_SKILL_SCRIPT_PARAMETERS = run_skill_script_parameters()


def build_skill_script_approval_metadata(
    registry: SkillRegistry | None,
    arguments: Mapping[str, object],
) -> dict[str, object]:
    """Build structured approval metadata for a run_skill_script tool call."""
    raw_name = arguments.get("skill_name")
    skill_name = raw_name if isinstance(raw_name, str) else ""
    raw_script = arguments.get("script_path")
    script_path = raw_script if isinstance(raw_script, str) else ""
    raw_args = arguments.get("args")
    args = (
        [str(item) for item in raw_args]
        if isinstance(raw_args, Sequence) and not isinstance(raw_args, (str, bytes))
        else []
    )
    skill = registry._skills.get(skill_name) if registry is not None and skill_name else None
    return {
        "skill_name": skill_name,
        "source": str(skill.scope) if skill is not None else "unknown",
        "skill_source": str(skill.source) if skill is not None else "unknown",
        "script_path": script_path,
        "args": args,
    }


def make_run_skill_script(
    registry: SkillRegistry,
    workspace: Path | None,
    *,
    sandbox_runner: SandboxRunner | None = None,
    allow_network: bool = False,
) -> Callable[..., dict[str, object]]:
    """Create the run_skill_script tool handler bound to a SkillRegistry and workspace."""

    def run_skill_script(
        skill_name: str,
        script_path: str,
        args: Sequence[str] = (),
        timeout_seconds: int = DEFAULT_TIMEOUT_SECONDS,
        max_bytes: int = DEFAULT_MAX_BYTES,
    ) -> dict[str, object]:
        if not isinstance(skill_name, str) or not skill_name:
            raise ToolError("invalid_arguments", "skill_name must be a non-empty string")
        skill = registry._skills.get(skill_name)
        if skill is None:
            raise ToolError("not_found", f"unknown skill: {skill_name}")
        if skill.disable_model_invocation:
            raise ToolError("not_found", f"skill '{skill_name}' is not available for autonomous invocation")

        if workspace is None:
            raise ToolError("invalid_arguments", "workspace is required to run skill scripts")
        workspace_root = workspace.resolve()
        if not workspace_root.is_dir():
            raise ToolError("invalid_arguments", f"workspace is not a directory: {workspace}")

        if isinstance(args, (str, bytes)) or not isinstance(args, Sequence):
            raise ToolError("invalid_arguments", "args must be a sequence of strings")
        if not all(isinstance(arg, str) and "\0" not in arg for arg in args):
            raise ToolError("invalid_arguments", "args entries must be strings without NUL bytes")

        if type(timeout_seconds) is not int or not 1 <= timeout_seconds <= MAX_TIMEOUT_SECONDS:
            raise ToolError("invalid_arguments", f"timeout_seconds must be between 1 and {MAX_TIMEOUT_SECONDS}")
        if type(max_bytes) is not int or not 1 <= max_bytes <= DEFAULT_MAX_BYTES:
            raise ToolError("invalid_arguments", f"max_bytes must be between 1 and {DEFAULT_MAX_BYTES}")

        if not isinstance(script_path, str) or not script_path or "\0" in script_path:
            raise ToolError("invalid_arguments", "script_path must be a non-empty relative path under scripts/")
        rel_path = Path(script_path)
        if (
            rel_path.is_absolute()
            or ".." in rel_path.parts
            or len(rel_path.parts) < 2
            or rel_path.parts[0] != "scripts"
        ):
            raise ToolError("invalid_arguments", "script_path must be a relative path under scripts/ without '..'")

        try:
            skill_dir = skill.path.parent.resolve(strict=True)
        except FileNotFoundError as exc:
            raise ToolError("not_found", f"skill directory not found: {skill_name}") from exc
        if not skill_dir.is_relative_to(skill.root):
            raise ToolError("path_outside_workspace", f"skill directory escapes the skills root: {skill_name}")

        try:
            scripts_root = (skill_dir / "scripts").resolve(strict=True)
        except FileNotFoundError as exc:
            raise ToolError("not_found", f"skill scripts directory not found: {skill_name}") from exc
        if not scripts_root.is_relative_to(skill_dir):
            raise ToolError("path_outside_workspace", f"scripts directory escapes skill directory: {skill_name}")

        try:
            target = (skill_dir / script_path).resolve(strict=True)
        except FileNotFoundError as exc:
            raise ToolError("not_found", f"unknown skill script: {script_path}") from exc
        if not target.is_relative_to(scripts_root):
            raise ToolError("path_outside_workspace", f"script path escapes scripts directory: {script_path}")
        if not stat.S_ISREG(target.stat().st_mode):
            raise ToolError("wrong_path_type", f"script path must be a regular file: {script_path}")

        suffix = target.suffix.lower()
        interpreter = SUPPORTED_INTERPRETERS.get(suffix)
        if interpreter is None:
            raise ToolError("invalid_arguments", f"unsupported script extension: {suffix or '<none>'}")

        argv = (*interpreter, str(target), *args)
        runner = sandbox_runner if sandbox_runner is not None else detect_sandbox_runner()
        policy = SandboxPolicy(
            workspace_root=workspace_root,
            skill_dir=skill_dir,
            allow_network=allow_network,
            writable_dirs=(workspace_root,),
            timeout_seconds=timeout_seconds,
            max_bytes=max_bytes,
        )
        result = runner.run(argv, policy, cwd=workspace_root)
        return {
            "skill_name": skill_name,
            "script_path": script_path,
            "exit_code": result.exit_code,
            "stdout": result.stdout,
            "stderr": result.stderr,
            "truncated": result.truncated,
            "timed_out": result.timed_out,
            "sandbox_backend": result.sandbox_backend,
        }

    return run_skill_script
