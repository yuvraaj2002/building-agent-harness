"""Tests for configurable skill_sources and Level 1/2/3 progressive disclosure."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from harness.api import runtime_factory
from harness.api.app import create_app
from harness.enums import RoleEnum, SkillScope, SkillSource
from harness.providers.model_metadata import ModelMetadata
from harness.runtime import AgentRuntime
from harness.settings.session import SessionSettings, SessionSettingsStore
from harness.settings.workspace import WorkspaceSettings, WorkspaceSettingsStore
from harness.skills import SkillRegistry
from harness.tools import ToolRegistry
from harness.tools.load_skill import make_load_skill
from harness.types import Message, Session
from harness.types.tool_result import ToolError


def _write_skill(
    root: Path,
    folder: str,
    name: str,
    *,
    description: str = "Skill description.",
    body: str = "Skill instructions.",
    extra_frontmatter: str = "",
    resources: dict[str, str] | None = None,
) -> Path:
    skill_dir = root / folder / "skills" / name
    skill_dir.mkdir(parents=True, exist_ok=True)
    frontmatter = f"---\nname: {name}\ndescription: {description}\n"
    if extra_frontmatter:
        frontmatter += extra_frontmatter.rstrip("\n") + "\n"
    frontmatter += f"---\n{body}\n"
    (skill_dir / "SKILL.md").write_text(frontmatter, encoding="utf-8")
    for rel, content in (resources or {}).items():
        res_path = skill_dir / rel
        res_path.parent.mkdir(parents=True, exist_ok=True)
        res_path.write_text(content, encoding="utf-8")
    return skill_dir


def test_skill_sources_filtering_and_canonical_precedence(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    home = tmp_path / "home"
    workspace = tmp_path / "workspace"
    home.mkdir()
    workspace.mkdir()
    monkeypatch.setattr(Path, "home", lambda: home)

    _write_skill(workspace, ".agents", "shared", description="ws-agents")
    _write_skill(workspace, ".claude", "shared", description="ws-claude")
    _write_skill(workspace, ".codex", "shared", description="ws-codex")
    _write_skill(home, ".agents", "shared", description="user-agents")

    _write_skill(workspace, ".claude", "claude-only", description="ws-claude-only")
    _write_skill(home, ".codex", "codex-only", description="user-codex-only")

    # Default / all sources: Workspace > User, .agents > .claude > .codex
    registry = SkillRegistry()
    all_skills = registry.discover_skills(workspace)
    assert all_skills["shared"].description == "ws-agents"
    assert all_skills["shared"].scope == SkillScope.WORKSPACE
    assert all_skills["shared"].source == SkillSource.AGENTS
    assert set(all_skills) == {"shared", "claude-only", "codex-only"}

    # Filter out .agents: workspace .claude wins over workspace .codex and user .agents
    no_agents = registry.discover_skills(
        workspace, sources=[SkillSource.CODEX, SkillSource.CLAUDE],
    )
    assert no_agents["shared"].description == "ws-claude"
    assert no_agents["shared"].source == SkillSource.CLAUDE
    assert set(no_agents) == {"shared", "claude-only", "codex-only"}

    # Filter to only .codex
    codex_only = registry.discover_skills(workspace, sources=[SkillSource.CODEX])
    assert codex_only["shared"].description == "ws-codex"
    assert set(codex_only) == {"shared", "codex-only"}


def test_disable_model_invocation_and_user_invocable_flags(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    home = tmp_path / "home"
    data_dir = tmp_path / "data"
    workspace = tmp_path / "workspace"
    home.mkdir()
    data_dir.mkdir()
    workspace.mkdir()
    monkeypatch.setattr(Path, "home", lambda: home)
    monkeypatch.setenv("HARNESS_DATA_DIR", str(data_dir))
    monkeypatch.setattr(
        runtime_factory.provider_registry,
        "create_model",
        lambda *args, **kwargs: SimpleNamespace(metadata=ModelMetadata(), close=lambda: None),
    )

    _write_skill(workspace, ".agents", "normal-skill", description="Normal skill.")
    _write_skill(
        workspace,
        ".agents",
        "manual-only",
        description="Manual only.",
        extra_frontmatter="disable-model-invocation: true",
    )
    _write_skill(
        workspace,
        ".agents",
        "model-only",
        description="Model only.",
        extra_frontmatter="user-invocable: false",
    )

    # GET /skills excludes user-invocable: false, includes disable-model-invocation: true
    with TestClient(create_app()) as client:
        from harness.settings.workspace import WorkspaceSettings, WorkspaceSettingsStore

        WorkspaceSettingsStore(data_dir).save(
            workspace, WorkspaceSettings(trust_workspace_skills=True),
        )
        session = client.app.state.sessions.create(workspace=str(workspace))
        resp = client.get("/skills", params={"session_id": session.id})
        assert resp.status_code == 200
        names = {item["name"] for item in resp.json()}
        assert names == {"normal-skill", "manual-only"}

        # Also verify SessionSettingsStore filtering on GET /skills
        _write_skill(workspace, ".claude", "claude-skill", description="Claude skill.")
        transcript = client.app.state.sessions.open_transcript(session.id)
        SessionSettingsStore(data_dir).save(
            transcript,
            SessionSettings(skill_sources=[SkillSource.CLAUDE]),
        )
        filtered = client.get("/skills", params={"session_id": session.id})
        assert filtered.status_code == 200
        assert [item["name"] for item in filtered.json()] == ["claude-skill"]

    # Runtime excludes disable-model-invocation: true from available_skills and load_skill
    session_obj = Session(id="s1", workspace=str(workspace), provider="deepseek", model="test")
    runtime, resources, tool_registry = runtime_factory.build_runtime_for_session(
        session_obj,
        data_dir=data_dir,
        workspace_settings=WorkspaceSettings(trust_workspace_skills=True),
    )
    try:
        available_names = {name for name, _, _ in runtime.available_skills}
        assert available_names == {"normal-skill", "model-only", "claude-skill"}
        assert tool_registry.is_registered("load_skill")
        spec = next(s for s in tool_registry.specs() if s.name == "load_skill")
        with pytest.raises(ToolError, match="not available for autonomous loading") as exc:
            spec.handler(name="manual-only")
        assert exc.value.code == "not_found"
    finally:
        resources.close()


def test_load_skill_instructions_resources_and_deduplication(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    home = tmp_path / "home"
    workspace = tmp_path / "workspace"
    home.mkdir()
    workspace.mkdir()
    monkeypatch.setattr(Path, "home", lambda: home)

    _write_skill(
        workspace,
        ".agents",
        "ws-skill",
        description="Workspace skill.",
        body="Full workspace instructions.",
        resources={"scripts/run.sh": "#!/bin/sh\necho hi\n", "references/guide.md": "Guide text."},
    )
    _write_skill(
        home,
        ".claude",
        "user-skill",
        description="User skill.",
        body="User instructions.",
        resources={"templates/tmpl.txt": "Hello {{name}}"},
    )

    registry = SkillRegistry()
    registry.discover_skills(workspace)

    # Not yet loaded: returns framed instructions + sorted resources
    loader = make_load_skill(registry, already_loaded=["already-skill"])
    result = loader(name="ws-skill")
    assert result["name"] == "ws-skill"
    assert result["scope"] == "workspace"
    assert result["source"] == "agents"
    assert result["resources"] == ["references/guide.md", "scripts/run.sh"]
    assert "<untrusted_skill_instructions name=\"ws-skill\" scope=\"workspace\" source=\"agents\">" in str(result["instructions"])
    assert "Full workspace instructions." in str(result["instructions"])
    assert "</untrusted_skill_instructions>" in str(result["instructions"])

    # Already loaded in selected_skills: deduplicates instructions, still lists resources
    _write_skill(workspace, ".agents", "already-skill", resources={"notes.md": "Notes"})
    registry.discover_skills(workspace)
    loader_with_selected = make_load_skill(registry, already_loaded=["already-skill"])
    dedup = loader_with_selected(name="already-skill")
    assert dedup["already_loaded"] is True
    assert "already loaded in system context" in str(dedup["instructions"])
    assert dedup["resources"] == ["notes.md"]

    # Load bundled resource from workspace skill and user-scope skill
    res_ws = loader_with_selected(name="ws-skill", resource_path="references/guide.md")
    assert res_ws == {
        "name": "ws-skill",
        "resource_path": "references/guide.md",
        "content": "Guide text.",
    }
    res_user = loader_with_selected(name="user-skill", resource_path="templates/tmpl.txt")
    assert res_user == {
        "name": "user-skill",
        "resource_path": "templates/tmpl.txt",
        "content": "Hello {{name}}",
    }

    # Reject ../ traversal
    (workspace / "secret.txt").write_text("TOP SECRET", encoding="utf-8")
    with pytest.raises(ToolError, match="escapes skill directory") as exc:
        loader_with_selected(name="ws-skill", resource_path="../../../secret.txt")
    assert exc.value.code == "path_outside_workspace"

    # Reject missing resource
    with pytest.raises(ToolError, match="unknown skill resource") as missing_exc:
        loader_with_selected(name="ws-skill", resource_path="missing.txt")
    assert missing_exc.value.code == "not_found"


def test_runtime_model_input_and_context_signature_include_available_skills() -> None:
    model = SimpleNamespace(provider="deepseek", model="test", base_url=None, think=None)
    registry = ToolRegistry()
    rt_without = AgentRuntime(adapter=model, registry=registry)
    rt_with = AgentRuntime(
        adapter=model,
        registry=registry,
        available_skills=[("alpha", "Alpha desc", "workspace"), ("beta", "Beta desc", "user")],
    )

    _, _, _, history_without = rt_without._model_input([Message(role=RoleEnum.USER, content="hi")])
    assert len(history_without) == 1

    _, _, _, history_with = rt_with._model_input([Message(role=RoleEnum.USER, content="hi")])
    assert history_with[0].role == RoleEnum.SYSTEM
    system_text = history_with[0].content
    assert "<available_skills>" in system_text
    assert "</available_skills>" in system_text
    assert "- alpha (workspace): Alpha desc" in system_text
    assert "- beta (user): Beta desc" in system_text
    assert "load_skill(name=...)" in system_text

    sig_without = json.loads(rt_without._context_signature())
    sig_with = json.loads(rt_with._context_signature())
    assert sig_without["available_skills"] == []
    assert sig_with["available_skills"] == [
        ["alpha", "Alpha desc", "workspace"],
        ["beta", "Beta desc", "user"],
    ]
    assert sig_without != sig_with


def test_settings_skill_sources_validation_and_inheritance(tmp_path: Path) -> None:
    # Default canonical order
    ws_default = WorkspaceSettings()
    assert ws_default.skill_sources == [SkillSource.AGENTS, SkillSource.CLAUDE, SkillSource.CODEX]

    # Deduplication and canonical ordering
    ws_custom = WorkspaceSettings(
        skill_sources=[SkillSource.CODEX, SkillSource.AGENTS, SkillSource.CODEX],
    )
    assert ws_custom.skill_sources == [SkillSource.AGENTS, SkillSource.CODEX]

    # Empty list rejected
    with pytest.raises(ValueError, match="at least one source"):
        WorkspaceSettings(skill_sources=[])
    with pytest.raises(ValueError, match="at least one source"):
        SessionSettings(skill_sources=[])
    with pytest.raises(ValueError, match="null overrides"):
        SessionSettings.model_validate({"skill_sources": None})

    # Session inheritance and override
    inherited = SessionSettings().effective(ws_custom)
    assert inherited.skill_sources == [SkillSource.AGENTS, SkillSource.CODEX]

    overridden = SessionSettings(skill_sources=[SkillSource.CLAUDE]).effective(ws_custom)
    assert overridden.skill_sources == [SkillSource.CLAUDE]

    # Persistence round-trip via WorkspaceSettingsStore
    data_root = tmp_path / "data"
    workspace = tmp_path / "project"
    workspace.mkdir()
    store = WorkspaceSettingsStore(data_root)
    store.save(workspace, ws_custom)
    loaded = store.load(workspace)
    assert loaded.skill_sources == [SkillSource.AGENTS, SkillSource.CODEX]
