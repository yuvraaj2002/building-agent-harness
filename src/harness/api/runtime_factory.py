from __future__ import annotations

from collections.abc import Callable, Collection
from pathlib import Path

from harness.memory import context_config
from harness.memory.context_compaction import ContextCompaction, ContextCompactor
from harness.providers import DEFAULT_MODEL
from harness.providers.model_adapter import ModelAdapter
from harness.providers.registry import provider_registry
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
    disabled_tools: Collection[str] = (),
) -> tuple[AgentRuntime, ModelAdapter, ToolRegistry]:
    """Build the model, tools, and agent runtime used for one API run."""
    workspace = Path(session.workspace) if session.workspace else None
    # Preparing the tool registry for the workspace based upon Git availability or workspace availability.
    registry = _build_tool_registry(workspace, disabled_tools=disabled_tools)
    #Discovering and loading up these specific skills from the skill registry.
    selected_skills = _load_selected_skills(session, skill_names)
    model = provider_registry.create_model(
        session.provider,
        model=session.model or DEFAULT_MODEL,
        registry=registry,
    )

    # Every model can summarize through normal text generation.
    preview_compaction = _build_compaction_preview(model, session.model or DEFAULT_MODEL)
    runtime = AgentRuntime(
        adapter=model,
        registry=registry,
        max_steps=max_steps,
        max_run_seconds=max_run_seconds,
        preview_compaction=preview_compaction,
        selected_skills=selected_skills,
    )
    return runtime, model, registry


def _build_tool_registry(workspace: Path | None, *, disabled_tools: Collection[str] = ()) -> ToolRegistry:
    """Create the available workspace tools, excluding disabled names."""
    return from_workspace(
        workspace=workspace,
        allow_edits=workspace is not None,
        git_enabled=workspace is not None and GitClient(workspace).is_work_tree(),
        disabled_tools=disabled_tools,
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
    model: ModelAdapter, model_name: str,
) -> Callable[[list[Message], ContextSnapshot], ContextCompaction | None] | None:
    """Build normal text compaction without requiring provider counting APIs."""

    def preview(messages: list[Message], context: ContextSnapshot) -> ContextCompaction | None:
        input_budget = (
            context.context_window * context_config.COMPACTION_PREVIEW_BUDGET_PERCENT // 100
            - context.reserved_output
        )
        if input_budget <= 0:
            return None
        # Use the same provider/model with an empty registry: summarization cannot
        # request workspace tools, and estimation covers exactly this request.
        metadata = getattr(model, "metadata", None)
        kwargs = {"metadata": metadata} if metadata is not None else {}
        summarizer = provider_registry.create_model(model.provider, model=model_name, registry=ToolRegistry(), **kwargs)
        try:
            compactor = ContextCompactor(summarizer, model=model_name)
            cut = compactor.select_prefix(
                messages,
                input_budget=input_budget,
            )
            return compactor.compact(messages[:cut]) if cut else None
        finally:
            summarizer.close()

    return preview
