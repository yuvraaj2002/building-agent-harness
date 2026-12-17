from __future__ import annotations

import json
import os
from pathlib import Path

from harness.memory import context_config
from harness.memory.context_compaction import ContextCompaction, ContextCompactor
from harness.providers import DEFAULT_MODEL
from harness.providers.model_protocol import ContextPreflight, Model
from harness.providers.model_protocol import PromptEstimator, StructuredModel
from harness.providers.registry import create_model
from harness.runtime import AgentRuntime, DEFAULT_MAX_STEPS, DEFAULT_MAX_RUN_SECONDS
from harness.skills import SkillRegistry
from harness.tools import ToolRegistry, build_default_registry
from harness.types import Session
from harness.types.context import ContextSnapshot
from harness.types.message import Message
from harness.types.tool_result import ToolError
from harness.workspaces.repository import GitRepository


def build_runtime_for_session(
    session: Session, *, max_steps: int = DEFAULT_MAX_STEPS,
    max_run_seconds: float = DEFAULT_MAX_RUN_SECONDS,
    skill_names: list[str] | None = None,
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
    registry = build_default_registry(
        workspace=workspace, allow_edits=workspace is not None, checks=checks,
        git_enabled=workspace is not None and GitRepository(workspace).is_work_tree(),
    )

    names = list(dict.fromkeys(skill_names or []))
    if len(names) > 3:
        raise ToolError("invalid_arguments", "select at most three skills")
    selected_skills = []
    if names:
        skills = SkillRegistry()
        skills.discover_skills(session.workspace)
        instructions_by_name = []
        for name in names:
            try:
                instructions = skills.load_skill_instructions(name)
            except FileNotFoundError as exc:
                raise ToolError("not_found", f"skill is no longer available: {name}") from exc
            except (OSError, UnicodeError) as exc:
                raise ToolError("io_error", f"could not read skill: {name}") from exc
            instructions_by_name.append((name, instructions))
        selected_skills = instructions_by_name
    model = create_model(session.provider, model=session.model or DEFAULT_MODEL, registry=registry)
    preview_compaction = None
    if isinstance(model, PromptEstimator) and isinstance(model, StructuredModel):
        compactor = ContextCompactor(model, model=session.model or DEFAULT_MODEL)

        def preview_compaction(messages: list[Message], context: ContextSnapshot) -> ContextCompaction | None:
            input_budget = (
                context.context_window * context_config.COMPACTION_PREVIEW_BUDGET_PERCENT // 100
                - context_config.MAX_OUTPUT_TOKENS
            )
            if input_budget <= 0:
                return None
            cut = compactor.select_prefix(messages, input_budget=input_budget, count_tokens=lambda value: len(value))
            return compactor.compact(messages[:cut]) if cut else None

    runtime = AgentRuntime(
        model=model, registry=registry,
        preflight=model.preflight if isinstance(model, ContextPreflight) else None,
        max_steps=max_steps,
        max_run_seconds=max_run_seconds, preview_compaction=preview_compaction,
        selected_skills=selected_skills,
    )
    return runtime, model, registry
