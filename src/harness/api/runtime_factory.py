from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from harness.memory import context_config
from harness.memory.context_compaction import ContextCompaction, ContextCompactor
from harness.providers import DEFAULT_MODEL
from harness.providers.model_protocol import ContextPreflight, Model, ModelCapabilitiesProvider
from harness.providers.model_protocol import PromptEstimator, StructuredModel
from harness.providers.registry import create_model
from harness.runtime import AgentRuntime, DEFAULT_MAX_STEPS, DEFAULT_MAX_RUN_SECONDS
from harness.skills import SkillRegistry
from harness.tools import ToolRegistry, from_workspace
from harness.types import Session
from harness.types.context import ContextSnapshot
from harness.types.message import Message
from harness.types.tool_result import ToolError
from harness.workspaces.git import GitClient


def build_runtime_for_session(
    session: Session, *, max_steps: int = DEFAULT_MAX_STEPS,
    max_run_seconds: float = DEFAULT_MAX_RUN_SECONDS,
    skill_names: list[str] | None = None,
) -> tuple[AgentRuntime, Model, ToolRegistry]:
    """Build the model, tools, and agent runtime used for one API run."""
    workspace = Path(session.workspace) if session.workspace else None
    # Preparing the tool registry for the workspace based upon Git availability or workspace availability.
    registry = _build_tool_registry(workspace)
    #Discovering and loading up these specific skills from the skill registry.
    selected_skills = _load_selected_skills(session, skill_names)
    model = create_model(
        session.provider,
        model=session.model or DEFAULT_MODEL,
        registry=registry,
    )

    # Some models can estimate tokens, so give the runtime a way to preview compaction.
    preview_compaction = _build_compaction_preview(model, session.model or DEFAULT_MODEL)
    runtime = AgentRuntime(
        model=model,
        registry=registry,
        preflight=model.preflight if isinstance(model, ContextPreflight) else None,
        max_steps=max_steps,
        max_run_seconds=max_run_seconds,
        preview_compaction=preview_compaction,
        selected_skills=selected_skills,
    )
    return runtime, model, registry


def _build_tool_registry(workspace: Path | None) -> ToolRegistry:
    """Create tools with edits and git access enabled only for a workspace."""
    return from_workspace(
        workspace=workspace,
        allow_edits=workspace is not None,
        git_enabled=workspace is not None and GitClient(workspace).is_work_tree(),
    )


def _load_selected_skills(
    session: Session, skill_names: list[str] | None,
) -> list[tuple[str, str]]:
    """Load the explicitly selected skills for one run.

    Returns a list of ``(skill_name, instructions)`` pairs. The instructions are
    kept separate here and later combined into one system message by the runtime.
    Skill names are deduplicated, limited to three, and loaded in request order.
    """
    names = list(dict.fromkeys(skill_names or []))
    if len(names) > 3:
        raise ToolError("invalid_arguments", "select at most three skills")
    if not names:
        return []

    skills = SkillRegistry()
    skills.discover_skills(session.workspace)
    selected: list[tuple[str, str]] = []
    for name in names:
        try:
            instructions = skills.load_skill_instructions(name)
        except FileNotFoundError as exc:
            raise ToolError("not_found", f"skill is no longer available: {name}") from exc
        except (OSError, UnicodeError) as exc:
            raise ToolError("io_error", f"could not read skill: {name}") from exc
        selected.append((name, instructions))
    return selected


def _build_compaction_preview(
    model: Model, model_name: str,
) -> Callable[[list[Message], ContextSnapshot], ContextCompaction | None] | None:
    """Return a context-compaction preview function when the model supports it."""
    capabilities = model.capabilities if isinstance(model, ModelCapabilitiesProvider) else None
    if (
        capabilities is not None
        and (not capabilities.structured_output or not capabilities.prompt_estimation)
    ):
        return None
    if not isinstance(model, PromptEstimator) or not isinstance(model, StructuredModel):
        return None

    compactor = ContextCompactor(model, model=model_name)

    def preview(messages: list[Message], context: ContextSnapshot) -> ContextCompaction | None:
        input_budget = (
            context.context_window * context_config.COMPACTION_PREVIEW_BUDGET_PERCENT // 100
            - context_config.MAX_OUTPUT_TOKENS
        )
        if input_budget <= 0:
            return None
        cut = compactor.select_prefix(
            messages,
            input_budget=input_budget,
            count_tokens=lambda value: len(value),
        )
        return compactor.compact(messages[:cut]) if cut else None

    return preview
