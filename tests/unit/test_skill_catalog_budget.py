"""Tests for Level-1 skill catalog budgeting, settings, and search_skills overflow tool."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from harness.api import runtime_factory
from harness.enums import SkillScope, SkillSource
from harness.runtime import AgentRuntime
from harness.settings.session import SessionSettings, SessionSettingsStore
from harness.settings.workspace import WorkspaceSettings, WorkspaceSettingsStore
from harness.session_events import TranscriptStore
from harness.skills import (
    DEFAULT_MAX_SKILL_CATALOG_CHARS,
    DEFAULT_MAX_SKILL_DESCRIPTION_CHARS,
    MIN_SKILL_CATALOG_CHARS,
    MIN_SKILL_DESCRIPTION_CHARS,
    Skill,
    SkillRegistry,
    build_skill_catalog,
    truncate_skill_description,
)
from harness.tools import ToolRegistry
from harness.tools.search_skills import make_search_skills
from harness.types import Session
from harness.types.tool_result import ToolError


def _make_skill(
    tmp_path: Path,
    name: str,
    description: str,
    *,
    scope: SkillScope = SkillScope.WORKSPACE,
    source: SkillSource = SkillSource.AGENTS,
    disable_model_invocation: bool = False,
) -> Skill:
    root = tmp_path / str(scope) / str(source)
    skill_dir = root / "skills" / name
    skill_dir.mkdir(parents=True, exist_ok=True)
    path = skill_dir / "SKILL.md"
    path.write_text(f"---\nname: {name}\ndescription: {description}\n---\nBody\n", encoding="utf-8")
    return Skill(
        name=name,
        description=description,
        path=path,
        scope=scope,
        root=root,
        source=source,
        disable_model_invocation=disable_model_invocation,
    )


def _write_disk_skill(root: Path, folder: str, name: str, description: str) -> None:
    skill_dir = root / folder / "skills" / name
    skill_dir.mkdir(parents=True, exist_ok=True)
    (skill_dir / "SKILL.md").write_text(
        f"---\nname: {name}\ndescription: {description}\n---\nInstructions for {name}.\n",
        encoding="utf-8",
    )


def test_truncate_skill_description_boundaries() -> None:
    assert truncate_skill_description("  hello   world\n\nfoo  ", 40) == "hello world foo"

    sentence_text = "Deploy service to staging. Also runs smoke tests and notifies Slack channels."
    truncated = truncate_skill_description(sentence_text, 45)
    assert len(truncated) <= 45
    assert truncated.endswith("...")
    assert truncated.startswith("Deploy service to staging.")

    word_text = "alpha beta gamma delta epsilon zeta eta theta iota kappa"
    word_cut = truncate_skill_description(word_text, 25)
    assert len(word_cut) <= 25
    assert word_cut.endswith("...")
    assert " " in word_cut[:-3]

    hard = truncate_skill_description("a" * 80, 15)
    assert hard == ("a" * 12) + "..."


def test_build_skill_catalog_enforces_precedence_and_budget(tmp_path: Path) -> None:
    skills = [
        _make_skill(tmp_path, "ws-first", "Workspace first skill description.", scope=SkillScope.WORKSPACE),
        _make_skill(tmp_path, "hidden", "Should not appear.", disable_model_invocation=True),
        _make_skill(tmp_path, "ws-second", "Workspace second skill description.", scope=SkillScope.WORKSPACE),
        _make_skill(tmp_path, "user-third", "User third skill description.", scope=SkillScope.USER),
    ]

    result = build_skill_catalog(
        skills,
        max_description_chars=40,
        max_catalog_chars=125,
    )

    assert result.total_available == 3
    assert [e.name for e in result.entries] == ["ws-first", "ws-second"]
    assert [s.name for s in result.omitted] == ["user-third"]
    assert result.total_chars <= 125


def test_build_skill_catalog_always_includes_first_entry(tmp_path: Path) -> None:
    skills = [
        _make_skill(tmp_path, "very-long-skill-name", "A" * 100),
        _make_skill(tmp_path, "second", "Short"),
    ]
    result = build_skill_catalog(skills, max_description_chars=60, max_catalog_chars=20)
    assert [e.name for e in result.entries] == ["very-long-skill-name"]
    assert [s.name for s in result.omitted] == ["second"]


def test_workspace_and_session_skill_budget_settings() -> None:
    ws = WorkspaceSettings()
    assert ws.max_skill_description_chars == DEFAULT_MAX_SKILL_DESCRIPTION_CHARS
    assert ws.max_skill_catalog_chars == DEFAULT_MAX_SKILL_CATALOG_CHARS

    with pytest.raises(ValidationError):
        WorkspaceSettings(max_skill_description_chars=MIN_SKILL_DESCRIPTION_CHARS - 1)
    with pytest.raises(ValidationError):
        WorkspaceSettings(max_skill_catalog_chars=MIN_SKILL_CATALOG_CHARS - 1)
    with pytest.raises(ValidationError):
        SessionSettings(max_skill_description_chars=None)  # type: ignore[arg-type]

    sess = SessionSettings(max_skill_description_chars=80)
    eff = sess.effective(ws)
    assert eff.max_skill_description_chars == 80
    assert eff.max_skill_catalog_chars == DEFAULT_MAX_SKILL_CATALOG_CHARS


def test_search_skills_tool_ranking_and_validation(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    home = tmp_path / "home"
    workspace = tmp_path / "workspace"
    home.mkdir()
    workspace.mkdir()
    monkeypatch.setattr(Path, "home", lambda: home)

    _write_disk_skill(workspace, ".agents", "deploy", "Deploy application to production.")
    _write_disk_skill(workspace, ".agents", "deploy-preview", "Deploy preview environment.")
    _write_disk_skill(home, ".agents", "release", "Runs deploy checks before tagging.")

    registry = SkillRegistry()
    registry.discover_skills(workspace)

    search = make_search_skills(registry, catalog_names=["deploy"])
    res = search(query="deploy", limit=10)
    assert res["total_matches"] == 3
    names = [item["name"] for item in res["skills"]]
    assert names == ["deploy", "deploy-preview", "release"]
    assert res["skills"][0]["in_catalog"] is True
    assert res["skills"][1]["in_catalog"] is False

    with pytest.raises(ToolError) as exc:
        search(query="   ")
    assert exc.value.code == "invalid_arguments"


def test_runtime_renders_overflow_notice_and_updates_signature() -> None:
    class _DummyAdapter:
        provider = "openrouter"
        model = "test-model"

    rt_no_overflow = AgentRuntime(
        adapter=_DummyAdapter(),
        registry=ToolRegistry(),
        available_skills=[("alpha", "First skill", "workspace")],
        omitted_skills_count=0,
    )
    rt_overflow = AgentRuntime(
        adapter=_DummyAdapter(),
        registry=ToolRegistry(),
        available_skills=[("alpha", "First skill", "workspace")],
        omitted_skills_count=5,
    )

    _, _, _, hist_no = rt_no_overflow._model_input([])
    _, _, _, hist_yes = rt_overflow._model_input([])
    assert "search_skills" not in hist_no[0].content
    assert "5 more skills omitted due to catalog budget" in hist_yes[0].content
    assert "search_skills(query=...)" in hist_yes[0].content
    assert rt_no_overflow._context_signature() != rt_overflow._context_signature()


def test_runtime_factory_registers_search_skills_only_on_overflow(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    home = tmp_path / "home"
    workspace = tmp_path / "workspace"
    data_dir = tmp_path / "data"
    home.mkdir()
    workspace.mkdir()
    data_dir.mkdir()
    monkeypatch.setattr(Path, "home", lambda: home)

    for i in range(6):
        _write_disk_skill(workspace, ".agents", f"skill-{i}", f"Detailed description number {i} for testing catalog.")

    ws_settings = WorkspaceSettings(
        max_skill_description_chars=40,
        max_skill_catalog_chars=200,
        trust_workspace_skills=True,
    )

    session = Session(
        id="sess-1",
        workspace=str(workspace),
        provider="openrouter",
        model="test-model",
    )

    monkeypatch.setattr(
        runtime_factory.provider_registry,
        "create_model",
        lambda *args, **kwargs: SimpleNamespace(provider="openrouter", model="test-model", metadata=None),
    )

    runtime, resources, registry = runtime_factory.build_runtime_for_session(
        session=session,
        data_dir=data_dir,
        workspace_settings=ws_settings,
        skill_names=[],
        max_steps=4,
        max_run_seconds=30.0,
    )
    try:
        assert runtime.omitted_skills_count > 0
        tool_names = {spec.name for spec in registry.specs()}
        assert "load_skill" in tool_names
        assert "search_skills" in tool_names
    finally:
        resources.close()

    runtime_fit, resources_fit, registry_fit = runtime_factory.build_runtime_for_session(
        session=session,
        data_dir=data_dir,
        workspace_settings=WorkspaceSettings(trust_workspace_skills=True),
        skill_names=[],
        max_steps=4,
        max_run_seconds=30.0,
    )
    try:
        assert runtime_fit.omitted_skills_count == 0
        fit_tool_names = {spec.name for spec in registry_fit.specs()}
        assert "load_skill" in fit_tool_names
        assert "search_skills" not in fit_tool_names
    finally:
        resources_fit.close()
