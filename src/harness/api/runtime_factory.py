from __future__ import annotations

from collections.abc import Collection
from contextlib import ExitStack
from pathlib import Path

from harness.memory import context_config
from harness.memory.context_manager import ContextManager
from harness.providers import DEFAULT_MODEL
from harness.providers.model_metadata import ModelMetadata, resolve_model_metadata
from harness.providers.registry import provider_registry
from harness.runtime import AgentRuntime, DEFAULT_MAX_STEPS, DEFAULT_MAX_RUN_SECONDS
from harness.session_events import TranscriptStore
from harness.settings.session import SessionSettings
from harness.settings.workspace import WorkspaceSettings
from harness.skills import (
    DEFAULT_MAX_SKILL_CATALOG_CHARS,
    DEFAULT_MAX_SKILL_DESCRIPTION_CHARS,
    SkillRegistry,
    build_skill_catalog,
)
from harness.skills.embeddings import SkillEmbeddingIndex, get_embedding_index
from harness.tools import ToolRegistry, from_workspace
from harness.tools.load_skill import LOAD_SKILL_PARAMETERS, frame_skill_instructions, make_load_skill
from harness.tools.run_skill_script import RUN_SKILL_SCRIPT_PARAMETERS, make_run_skill_script
from harness.tools.search_skills import SEARCH_SKILLS_PARAMETERS, make_search_skills
from harness.types import Session, ToolSpec
from harness.types.tool_result import ToolError
from harness.workspaces.git import GitClient


def _resolve_session_metadata(
    session: Session,
    session_settings: SessionSettings | None,
) -> ModelMetadata | None:
    """Build ModelMetadata from persisted SessionSettings limits when present."""
    if session_settings is None or (
        session_settings.context_window is None and session_settings.max_output_tokens is None
    ):
        return None
    base = resolve_model_metadata(session.provider or "", session.model or DEFAULT_MODEL)
    context_window = (
        session_settings.context_window
        if session_settings.context_window is not None
        else base.context_window
    )
    max_output_tokens = (
        session_settings.max_output_tokens
        if session_settings.max_output_tokens is not None
        else base.max_output_tokens
    )
    if max_output_tokens >= context_window and session_settings.max_output_tokens is None:
        max_output_tokens = max(1, context_window // 8)
    return ModelMetadata(
        context_window=context_window,
        max_output_tokens=max_output_tokens,
        supports_token_count_api=base.supports_token_count_api,
        context_window_source="session" if session_settings.context_window is not None else base.context_window_source,
        max_output_tokens_source="session" if session_settings.max_output_tokens is not None else base.max_output_tokens_source,
    )


def build_runtime_for_session(
    session: Session, *, max_steps: int = DEFAULT_MAX_STEPS,
    max_run_seconds: float = DEFAULT_MAX_RUN_SECONDS,
    skill_names: list[str] | None = None,
    disabled_tools: Collection[str] = (),
    session_settings: SessionSettings | None = None,
    workspace_settings: WorkspaceSettings | None = None,
    data_dir: Path | str | None = None,
) -> tuple[AgentRuntime, ExitStack, ToolRegistry]:
    """Build the run dependencies; caller closes the returned ExitStack after idle."""
    workspace = Path(session.workspace) if session.workspace else None
    effective_settings = (
        session_settings.effective(workspace_settings or WorkspaceSettings())
        if session_settings is not None
        else workspace_settings
    )
    skill_sources = effective_settings.skill_sources if effective_settings is not None else None
    disabled_skill_keys = (
        [(entry.name, entry.scope, entry.source) for entry in effective_settings.disabled_skills]
        if effective_settings is not None
        else ()
    )

    # Resolve tools and skills before opening provider clients.
    registry = _build_tool_registry(workspace, disabled_tools=disabled_tools)
    include_workspace_skills = (
        effective_settings is not None
        and effective_settings.trust_workspace_skills is True
    )
    skills_registry = SkillRegistry()
    discovered = skills_registry.discover_skills(
        session.workspace,
        sources=skill_sources,
        disabled_skills=disabled_skill_keys,
        include_workspace_skills=include_workspace_skills,
    )
    skill_search_mode = (
        effective_settings.skill_search_mode
        if effective_settings is not None
        else "hybrid"
    )
    embedding_index: SkillEmbeddingIndex | None = None
    if data_dir is not None and discovered and skill_search_mode == "hybrid":
        embedding_index = get_embedding_index(Path(data_dir))
        embedding_index.enqueue_missing(
            s for s in discovered.values() if not s.disable_model_invocation
        )
    selected_skills = _load_selected_skills(session, skill_names, registry=skills_registry)
    max_skill_description_chars = (
        effective_settings.max_skill_description_chars
        if effective_settings is not None
        else DEFAULT_MAX_SKILL_DESCRIPTION_CHARS
    )
    max_skill_catalog_chars = (
        effective_settings.max_skill_catalog_chars
        if effective_settings is not None
        else DEFAULT_MAX_SKILL_CATALOG_CHARS
    )
    catalog = build_skill_catalog(
        discovered.values(),
        max_description_chars=max_skill_description_chars,
        max_catalog_chars=max_skill_catalog_chars,
    )
    available_skills = [
        (entry.name, entry.description, entry.scope)
        for entry in catalog.entries
    ]
    registry.skills_registry = skills_registry
    if catalog.total_available > 0 and "load_skill" not in disabled_tools:
        registry.register(ToolSpec(
            name="load_skill",
            description="Load full instructions or a bundled resource file for an available skill.",
            parameters=LOAD_SKILL_PARAMETERS,
            handler=make_load_skill(
                skills_registry,
                already_loaded=[name for name, _ in selected_skills],
                tool_registry=registry,
            ),
        ))
    if catalog.total_available > 0 and workspace is not None and "run_skill_script" not in disabled_tools:
        registry.register(ToolSpec(
            name="run_skill_script",
            description="Run a bundled script from an available skill inside a sandbox.",
            parameters=RUN_SKILL_SCRIPT_PARAMETERS,
            handler=make_run_skill_script(skills_registry, workspace),
        ))
    if catalog.omitted and "search_skills" not in disabled_tools:
        registry.register(ToolSpec(
            name="search_skills",
            description="Search all available skills by keyword when the skill catalog is truncated.",
            parameters=SEARCH_SKILLS_PARAMETERS,
            handler=make_search_skills(
                skills_registry,
                catalog_names=[entry.name for entry in catalog.entries],
                embedding_index=embedding_index,
            ),
        ))
    saved_metadata = _resolve_session_metadata(session, session_settings)
    model_kwargs = {"metadata": saved_metadata} if saved_metadata is not None else {}
    model = provider_registry.create_model(
        session.provider,
        model=session.model or DEFAULT_MODEL,
        registry=registry,
        **model_kwargs,
    )

    # Setup owns the shared client, including rollback if later construction fails.
    with ExitStack() as resources:
        if close := getattr(model, "close", None):
            resources.callback(close)
        metadata = saved_metadata if saved_metadata is not None else getattr(model, "metadata", None)
        compaction_threshold_ratio = (
            effective_settings.compaction_threshold_ratio
            if effective_settings is not None
            else context_config.COMPACTION_THRESHOLD_RATIO
        )
        tail_preservation_ratio = (
            effective_settings.tail_preservation_ratio
            if effective_settings is not None
            else context_config.TAIL_PRESERVATION_RATIO
        )
        max_tool_output_chars = (
            effective_settings.max_tool_output_chars
            if effective_settings is not None
            else context_config.MAX_TOOL_OUTPUT_CHARS
        )
        hot_tail_messages = (
            effective_settings.hot_tail_messages
            if effective_settings is not None
            else context_config.HOT_TAIL_MESSAGES
        )
        context = (ContextManager(
            metadata, summarizer=model, model=session.model or DEFAULT_MODEL, ratio=compaction_threshold_ratio,
            near_threshold=(context_config.EXACT_COUNT_NEAR_THRESHOLD_MIN, context_config.EXACT_COUNT_NEAR_THRESHOLD_MAX),
            max_tool_output_chars=max_tool_output_chars,
            tail_ratio=tail_preservation_ratio,
        ) if isinstance(metadata, ModelMetadata) else None)
        tool_output_dir = (
            TranscriptStore(data_dir)
            .session_path(workspace_root=session.workspace, session_id=session.id)
            .parent
            / "tool_outputs"
        )
        runtime = AgentRuntime(
            adapter=model, registry=registry, context_manager=context,
            max_steps=max_steps, max_run_seconds=max_run_seconds,
            selected_skills=selected_skills,
            available_skills=available_skills,
            omitted_skills_count=len(catalog.omitted),
            max_tool_output_chars=max_tool_output_chars,
            tool_output_dir=tool_output_dir,
            hot_tail_messages=hot_tail_messages,
        )
        return runtime, resources.pop_all(), registry


def _build_tool_registry(workspace: Path | None, *, disabled_tools: Collection[str] = ()) -> ToolRegistry:
    """Create the available workspace tools, excluding disabled names."""
    return from_workspace(
        workspace=workspace,
        allow_edits=workspace is not None,
        git_enabled=workspace is not None and GitClient(workspace).is_work_tree(),
        disabled_tools=disabled_tools,
    )


def _load_selected_skills(
    session: Session,
    skill_names: list[str] | None,
    *,
    registry: SkillRegistry | None = None,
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

    skills = registry
    if skills is None:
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
        skill = skills._skills.get(name)
        if skill is not None:
            instructions = frame_skill_instructions(skill, instructions)
        selected.append((name, instructions))
    return selected
