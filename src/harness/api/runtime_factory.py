from __future__ import annotations

import json
import os
from pathlib import Path

from harness.memory import context_config
from harness.memory.context_compaction import ContextCompaction, ContextCompactor
from harness.memory.context_management import ContextWindow
from harness.providers import DEFAULT_HOST, DEFAULT_MODEL, OllamaModel
from harness.providers.model import Model
from harness.runtime import AgentRuntime, DEFAULT_MAX_STEPS, DEFAULT_MAX_RUN_SECONDS
from harness.skills import SkillRegistry
from harness.tools import ToolRegistry, build_default_registry
from harness.types import Session, ToolSpec
from harness.types.context import ContextSnapshot
from harness.types.message import Message
from harness.types.tool_result import ToolError


def build_runtime_for_session(
    session: Session, *, max_steps: int = DEFAULT_MAX_STEPS,
    max_run_seconds: float = DEFAULT_MAX_RUN_SECONDS,
    skill_name: str | None = None,
) -> tuple[AgentRuntime, Model, ToolRegistry]:
    """Construct model + registry + runtime for an API session."""
    workspace = Path(session.workspace) if session.workspace else None
    source = Path(session.source_repo).resolve() if session.source_repo else None
    managed = (
        workspace is not None and source is not None and session.baseline_sha is not None
        and workspace.resolve() != source
    )
    checks = None
    if managed:
        configured = json.loads(os.environ.get("HARNESS_RUN_CHECKS", "{}"))
        if not isinstance(configured, dict):
            raise ValueError("HARNESS_RUN_CHECKS must be a JSON object keyed by source repository")
        checks = configured.get(str(source), {})
        if not isinstance(checks, dict):
            raise ValueError("HARNESS_RUN_CHECKS repository entry must map check names to argument arrays")
    registry = build_default_registry(workspace=workspace, allow_edits=managed, checks=checks)

    label = (session.model or DEFAULT_MODEL).strip() or DEFAULT_MODEL
    host = os.environ.get("OLLAMA_HOST", DEFAULT_HOST)
    skills = SkillRegistry.from_environment()
    skill_catalog = ""
    if skills is not None:
        skill_catalog = skills.catalog()
        if skill_catalog:
            registry.register(ToolSpec(
                name="load_skill",
                description="Read instructions for a skill listed in Available skills.",
                parameters={
                    "type": "object",
                    "additionalProperties": False,
                    "properties": {"name": {"type": "string", "minLength": 1, "maxLength": 64}},
                    "required": ["name"],
                },
                handler=skills.load,
            ))
    selected_skill = None
    if skill_name is not None:
        if skills is None:
            raise ToolError("not_found", f"unknown skill: {skill_name}")
        try:
            instructions = skills.load(skill_name)
        except FileNotFoundError as exc:
            raise ToolError("not_found", f"skill is no longer available: {skill_name}") from exc
        except (OSError, UnicodeError) as exc:
            raise ToolError("io_error", f"could not read skill: {skill_name}") from exc
        selected_skill = (skill_name, instructions)
    model = OllamaModel(registry, model=label, host=host, skill_catalog=skill_catalog)
    compactor = ContextCompactor(model, model=label)

    def preview_compaction(messages: list[Message], context: ContextSnapshot) -> ContextCompaction | None:
        # The agent preflight already verified the loaded Liquid model and allocation.
        input_budget = (
            context.context_window * context_config.COMPACTION_PREVIEW_BUDGET_PERCENT // 100
            - context_config.MAX_OUTPUT_TOKENS
        )
        if input_budget <= 0:
            return None
        cut = compactor.select_prefix(
            messages, input_budget=input_budget, count_tokens=ContextWindow.count_liquid_prompt,
        )
        if cut == 0:
            return None
        return compactor.compact(messages[:cut])

    runtime = AgentRuntime(
        model=model, registry=registry, preflight=model.preflight, max_steps=max_steps,
        max_run_seconds=max_run_seconds, preview_compaction=preview_compaction,
        selected_skill=selected_skill,
    )
    return runtime, model, registry
