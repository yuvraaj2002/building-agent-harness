"""Unit tests for disabled_skills configuration and pre-precedence filtering."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from harness.api import runtime_factory
from harness.api.app import create_app
from harness.enums import SkillScope, SkillSource
from harness.providers.model_metadata import ModelMetadata
from harness.settings.session import SessionSettings, SessionSettingsStore
from harness.settings.workspace import WorkspaceSettings, WorkspaceSettingsStore
from harness.skills import Skill, SkillRegistry
from harness.types import Session
from harness.types.tool_result import ToolError


def _write_skill(
    root: Path,
    folder: str,
    name: str,
    *,
    description: str = "Skill description.",
    body: str = "Skill instructions.",
) -> Path:
    skill_dir = root / folder / "skills" / name
    skill_dir.mkdir(parents=True, exist_ok=True)
    (skill_dir / "SKILL.md").write_text(
        f"---\nname: {name}\ndescription: {description}\n---\n{body}\n",
        encoding="utf-8",
    )
    return skill_dir


def test_workspace_settings_disabled_skills_default_dedup_sort_and_validation() -> None:
    assert WorkspaceSettings().disabled_skills == []

    settings = WorkspaceSettings(
        disabled_skills=[
            {"name": "zebra", "scope": "user", "source": "codex"},
            {"name": "alpha", "scope": "workspace", "source": "claude"},
            {"name": "alpha", "scope": "user", "source": "agents"},
            {"name": "alpha", "scope": "workspace", "source": "agents"},
            {"name": "alpha", "scope": "workspace", "source": "agents"},
            {"name": "zebra", "scope": "user", "source": "codex"},
        ],
    )
    assert [(item.name, str(item.scope), str(item.source)) for item in settings.disabled_skills] == [
        ("alpha", "user", "agents"),
        ("alpha", "workspace", "agents"),
        ("alpha", "workspace", "claude"),
        ("zebra", "user", "codex"),
    ]

    # Extra keys rejected
    with pytest.raises(ValidationError):
        WorkspaceSettings(
            disabled_skills=[
                {"name": "alpha", "scope": "workspace", "source": "agents", "extra": True},
            ],
        )

    # Invalid scope rejected
    with pytest.raises(ValidationError):
        WorkspaceSettings(
            disabled_skills=[
                {"name": "alpha", "scope": "global", "source": "agents"},
            ],
        )

    # Invalid source rejected
    with pytest.raises(ValidationError):
        WorkspaceSettings(
            disabled_skills=[
                {"name": "alpha", "scope": "workspace", "source": "unknown"},
            ],
        )

    # Empty name rejected
    with pytest.raises(ValidationError):
        WorkspaceSettings(
            disabled_skills=[
                {"name": "", "scope": "workspace", "source": "agents"},
            ],
        )


def test_workspace_settings_store_backwards_compatible_without_disabled_skills(tmp_path: Path) -> None:
    data_root = tmp_path / "data"
    workspace = tmp_path / "project"
    workspace.mkdir()

    store = WorkspaceSettingsStore(data_root)
    settings_path = store._path(workspace)
    settings_path.parent.mkdir(parents=True, exist_ok=True)
    settings_path.write_text(
        json.dumps({"disabled_tools": ["run_shell"]}) + "\n",
        encoding="utf-8",
    )

    loaded = store.load(workspace)
    assert loaded.disabled_tools == ["run_shell"]
    assert loaded.disabled_skills == []


def test_session_settings_disabled_skills_override_and_inheritance() -> None:
    assert SessionSettings().disabled_skills is None

    with pytest.raises(ValidationError):
        SessionSettings.model_validate({"disabled_skills": None})

    defaults = WorkspaceSettings(
        disabled_skills=[
            {"name": "deploy", "scope": "workspace", "source": "agents"},
        ],
    )

    # Unset inherits workspace disabled_skills
    inherited = SessionSettings().effective(defaults)
    assert [(item.name, item.scope, item.source) for item in inherited.disabled_skills] == [
        ("deploy", SkillScope.WORKSPACE, SkillSource.AGENTS),
    ]

    # Explicit list overrides workspace disabled_skills
    overridden = SessionSettings(
        disabled_skills=[
            {"name": "review", "scope": "user", "source": "claude"},
        ],
    ).effective(defaults)
    assert [(item.name, item.scope, item.source) for item in overridden.disabled_skills] == [
        ("review", SkillScope.USER, SkillSource.CLAUDE),
    ]

    # Explicit empty list clears workspace disabled_skills
    cleared = SessionSettings(disabled_skills=[]).effective(defaults)
    assert cleared.disabled_skills == []


def test_discover_skills_disabling_only_copy_removes_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    home = tmp_path / "home"
    workspace = tmp_path / "workspace"
    home.mkdir()
    workspace.mkdir()
    monkeypatch.setattr(Path, "home", lambda: home)
    SkillRegistry.clear_cache()

    _write_skill(workspace, ".agents", "deploy", description="Deploy skill.", body="Deploy body.")
    _write_skill(workspace, ".agents", "lint", description="Lint skill.", body="Lint body.")

    registry = SkillRegistry()
    discovered = registry.discover_skills(
        workspace,
        disabled_skills={("deploy", SkillScope.WORKSPACE, SkillSource.AGENTS)},
    )
    assert set(discovered) == {"lint"}
    with pytest.raises(ToolError) as exc:
        registry.load_skill_instructions("deploy")
    assert exc.value.code == "not_found"


def test_discover_skills_pre_precedence_fallback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    home = tmp_path / "home"
    workspace = tmp_path / "workspace"
    home.mkdir()
    workspace.mkdir()
    monkeypatch.setattr(Path, "home", lambda: home)
    SkillRegistry.clear_cache()

    _write_skill(workspace, ".agents", "deploy", description="WS deploy.", body="Workspace deploy body.")
    _write_skill(home, ".agents", "deploy", description="User deploy.", body="User deploy body.")

    registry = SkillRegistry()
    discovered = registry.discover_skills(
        workspace,
        disabled_skills={("deploy", SkillScope.WORKSPACE, SkillSource.AGENTS)},
    )
    assert set(discovered) == {"deploy"}
    assert discovered["deploy"].scope == SkillScope.USER
    assert discovered["deploy"].source == SkillSource.AGENTS
    assert discovered["deploy"].description == "User deploy."
    assert registry.load_skill_instructions("deploy") == "User deploy body."


def test_discover_skills_exact_scope_and_source_matching(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    home = tmp_path / "home"
    workspace = tmp_path / "workspace"
    home.mkdir()
    workspace.mkdir()
    monkeypatch.setattr(Path, "home", lambda: home)
    SkillRegistry.clear_cache()

    _write_skill(workspace, ".agents", "deploy", description="WS agents.", body="WS agents body.")
    _write_skill(workspace, ".claude", "deploy-claude", description="WS claude.", body="WS claude body.")
    _write_skill(home, ".agents", "deploy-user", description="User agents.", body="User agents body.")

    # Disabling (deploy, USER, AGENTS) must not hide workspace .agents/deploy
    ws_agents_reg = SkillRegistry()
    ws_agents_skills = ws_agents_reg.discover_skills(
        workspace,
        disabled_skills={("deploy", SkillScope.USER, SkillSource.AGENTS)},
    )
    assert "deploy" in ws_agents_skills
    assert ws_agents_skills["deploy"].scope == SkillScope.WORKSPACE
    assert ws_agents_skills["deploy"].source == SkillSource.AGENTS
    assert ws_agents_reg.load_skill_instructions("deploy") == "WS agents body."

    # Also verify workspace .claude/deploy is not hidden when (deploy, USER, AGENTS) is disabled
    ws_claude_workspace = tmp_path / "workspace_claude"
    ws_claude_workspace.mkdir()
    _write_skill(ws_claude_workspace, ".claude", "deploy", description="WS claude.", body="WS claude body.")

    ws_claude_reg = SkillRegistry()
    ws_claude_skills = ws_claude_reg.discover_skills(
        ws_claude_workspace,
        disabled_skills={("deploy", SkillScope.USER, SkillSource.AGENTS)},
    )
    assert "deploy" in ws_claude_skills
    assert ws_claude_skills["deploy"].scope == SkillScope.WORKSPACE
    assert ws_claude_skills["deploy"].source == SkillSource.CLAUDE
    assert ws_claude_reg.load_skill_instructions("deploy") == "WS claude body."


def test_discover_skills_different_disabled_sets_reuse_scan_cache(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    home = tmp_path / "home"
    workspace = tmp_path / "workspace"
    home.mkdir()
    workspace.mkdir()
    monkeypatch.setattr(Path, "home", lambda: home)
    SkillRegistry.clear_cache()

    _write_skill(workspace, ".agents", "deploy", description="WS deploy.", body="WS body.")
    _write_skill(home, ".agents", "deploy", description="User deploy.", body="User body.")
    _write_skill(workspace, ".agents", "lint", description="Lint.", body="Lint body.")

    scan_calls = 0
    original_scan = SkillRegistry._scan_directory

    def counting_scan(self: SkillRegistry, root: Path, **kwargs: object) -> dict[str, Skill]:
        nonlocal scan_calls
        scan_calls += 1
        return original_scan(self, root, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(SkillRegistry, "_scan_directory", counting_scan)

    # First call populates the cache for both workspace/.agents and user/.agents.
    all_skills = SkillRegistry().discover_skills(workspace)
    assert all_skills["deploy"].scope == SkillScope.WORKSPACE
    assert set(all_skills) == {"deploy", "lint"}
    assert scan_calls == 2

    # Disabling workspace deploy reuses cache with zero re-scans.
    fallback = SkillRegistry().discover_skills(
        workspace,
        disabled_skills={("deploy", SkillScope.WORKSPACE, SkillSource.AGENTS)},
    )
    assert fallback["deploy"].scope == SkillScope.USER
    assert set(fallback) == {"deploy", "lint"}
    assert scan_calls == 2

    # Disabling lint as well still reuses cache with zero re-scans.
    reduced = SkillRegistry().discover_skills(
        workspace,
        disabled_skills={
            ("deploy", SkillScope.WORKSPACE, SkillSource.AGENTS),
            ("lint", SkillScope.WORKSPACE, SkillSource.AGENTS),
        },
    )
    assert set(reduced) == {"deploy"}
    assert reduced["deploy"].scope == SkillScope.USER
    assert scan_calls == 2


def test_get_skills_excludes_disabled_and_returns_fallback(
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
    SkillRegistry.clear_cache()

    _write_skill(workspace, ".agents", "only-ws", description="Only workspace.")
    _write_skill(workspace, ".agents", "deploy", description="WS deploy.")
    _write_skill(home, ".agents", "deploy", description="User deploy.")

    with TestClient(create_app()) as client:
        from harness.settings.workspace import WorkspaceSettings, WorkspaceSettingsStore

        WorkspaceSettingsStore(data_dir).save(
            workspace, WorkspaceSettings(trust_workspace_skills=True),
        )
        session = client.app.state.sessions.create(workspace=str(workspace))
        transcript = client.app.state.sessions.open_transcript(session.id)
        SessionSettingsStore(data_dir).save(
            transcript,
            SessionSettings(
                disabled_skills=[
                    {"name": "only-ws", "scope": "workspace", "source": "agents"},
                    {"name": "deploy", "scope": "workspace", "source": "agents"},
                ],
            ),
        )

        resp = client.get("/skills", params={"session_id": session.id})
        assert resp.status_code == 200
        items = resp.json()
        assert len(items) == 1
        assert items[0]["name"] == "deploy"
        assert items[0]["scope"] == "user"
        assert items[0]["source"] == "agents"
        assert items[0]["description"] == "User deploy."
        assert "disabled" not in items[0]


def test_get_skills_include_disabled_returns_disabled_and_non_user_invocable(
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
    SkillRegistry.clear_cache()

    _write_skill(workspace, ".agents", "enabled-skill", description="Enabled skill.")
    _write_skill(workspace, ".agents", "disabled-skill", description="Disabled skill.")
    auto_dir = workspace / ".agents" / "skills" / "auto-only"
    auto_dir.mkdir(parents=True, exist_ok=True)
    (auto_dir / "SKILL.md").write_text(
        "---\nname: auto-only\ndescription: Auto only skill.\nuser-invocable: false\n---\nBody.\n",
        encoding="utf-8",
    )

    with TestClient(create_app()) as client:
        from harness.settings.workspace import WorkspaceSettings, WorkspaceSettingsStore

        WorkspaceSettingsStore(data_dir).save(
            workspace, WorkspaceSettings(trust_workspace_skills=True),
        )
        session = client.app.state.sessions.create(workspace=str(workspace))
        transcript = client.app.state.sessions.open_transcript(session.id)
        SessionSettingsStore(data_dir).save(
            transcript,
            SessionSettings(
                disabled_skills=[
                    {"name": "disabled-skill", "scope": "workspace", "source": "agents"},
                ],
            ),
        )

        # Default excludes disabled and non-user_invocable skills
        default_resp = client.get("/skills", params={"session_id": session.id})
        assert default_resp.status_code == 200
        assert [item["name"] for item in default_resp.json()] == ["enabled-skill"]

        # include_disabled=true returns all discovered skills with disabled flag
        resp = client.get(
            "/skills",
            params={"session_id": session.id, "include_disabled": "true"},
        )
        assert resp.status_code == 200
        by_name = {item["name"]: item for item in resp.json()}
        assert set(by_name) == {"auto-only", "disabled-skill", "enabled-skill"}
        assert by_name["enabled-skill"]["disabled"] is False
        assert by_name["disabled-skill"]["disabled"] is True
        assert by_name["auto-only"]["disabled"] is False


def test_build_runtime_for_session_applies_disabled_skills_and_fallback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    home = tmp_path / "home"
    data_dir = tmp_path / "data"
    workspace = tmp_path / "workspace"
    home.mkdir()
    data_dir.mkdir()
    workspace.mkdir()
    monkeypatch.setattr(Path, "home", lambda: home)
    monkeypatch.setattr(
        runtime_factory.provider_registry,
        "create_model",
        lambda *args, **kwargs: SimpleNamespace(metadata=ModelMetadata(), close=lambda: None),
    )
    SkillRegistry.clear_cache()

    _write_skill(workspace, ".agents", "only-ws", description="Only workspace.", body="Only ws body.")
    _write_skill(workspace, ".agents", "deploy", description="WS deploy.", body="WS deploy body.")
    _write_skill(home, ".agents", "deploy", description="User deploy.", body="User deploy body.")

    workspace_settings = WorkspaceSettings(
        disabled_skills=[
            {"name": "only-ws", "scope": "workspace", "source": "agents"},
            {"name": "deploy", "scope": "workspace", "source": "agents"},
        ],
    )
    WorkspaceSettingsStore(data_dir).save(workspace, workspace_settings)

    session_obj = Session(id="disabled-skills-rt", workspace=str(workspace), provider="deepseek", model="test")
    runtime, resources, tool_registry = runtime_factory.build_runtime_for_session(
        session_obj, data_dir=data_dir, workspace_settings=workspace_settings,
    )
    try:
        assert runtime.available_skills == [("deploy", "User deploy.", "user")]
        load_skill_spec = next(s for s in tool_registry.specs() if s.name == "load_skill")

        with pytest.raises(ToolError) as exc:
            load_skill_spec.handler(name="only-ws")
        assert exc.value.code == "not_found"

        loaded = load_skill_spec.handler(name="deploy")
        assert loaded["name"] == "deploy"
        assert loaded["scope"] == "user"
        assert loaded["source"] == "agents"
        assert "<untrusted_skill_instructions name=\"deploy\" scope=\"user\" source=\"agents\">" in str(loaded["instructions"])
        assert "User deploy body." in str(loaded["instructions"])
        assert "</untrusted_skill_instructions>" in str(loaded["instructions"])
    finally:
        resources.close()


def test_discover_skills_tracks_shadows_dynamically_with_zero_rescans(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    home = tmp_path / "home"
    workspace = tmp_path / "workspace"
    home.mkdir()
    workspace.mkdir()
    monkeypatch.setattr(Path, "home", lambda: home)
    SkillRegistry.clear_cache()

    _write_skill(workspace, ".agents", "deploy", description="WS agents deploy.")
    _write_skill(workspace, ".claude", "deploy", description="WS claude deploy.")
    _write_skill(home, ".agents", "deploy", description="User agents deploy.")
    _write_skill(workspace, ".agents", "lint", description="Lint.")

    scan_calls = 0
    original_scan = SkillRegistry._scan_directory

    def counting_scan(self: SkillRegistry, root: Path, **kwargs: object) -> dict[str, Skill]:
        nonlocal scan_calls
        scan_calls += 1
        return original_scan(self, root, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(SkillRegistry, "_scan_directory", counting_scan)

    # All enabled: workspace/.agents wins and shadows workspace/.claude + user/.agents
    reg1 = SkillRegistry()
    discovered1 = reg1.discover_skills(workspace)
    assert discovered1["deploy"].scope == SkillScope.WORKSPACE
    assert discovered1["deploy"].source == SkillSource.AGENTS
    assert [(s.scope, s.source) for s in reg1.shadows_for("deploy")] == [
        (SkillScope.WORKSPACE, SkillSource.CLAUDE),
        (SkillScope.USER, SkillSource.AGENTS),
    ]
    assert reg1.shadows_for("lint") == ()
    assert scan_calls == 3

    # Disabling workspace/.agents promotes workspace/.claude (now shadowing user/.agents) with zero rescans
    reg2 = SkillRegistry()
    discovered2 = reg2.discover_skills(
        workspace,
        disabled_skills={("deploy", SkillScope.WORKSPACE, SkillSource.AGENTS)},
    )
    assert discovered2["deploy"].scope == SkillScope.WORKSPACE
    assert discovered2["deploy"].source == SkillSource.CLAUDE
    assert [(s.scope, s.source) for s in reg2.shadows_for("deploy")] == [
        (SkillScope.USER, SkillSource.AGENTS),
    ]
    assert scan_calls == 3

    # Disabling both workspace copies promotes user/.agents with empty shadows and zero rescans
    reg3 = SkillRegistry()
    discovered3 = reg3.discover_skills(
        workspace,
        disabled_skills={
            ("deploy", SkillScope.WORKSPACE, SkillSource.AGENTS),
            ("deploy", SkillScope.WORKSPACE, SkillSource.CLAUDE),
        },
    )
    assert discovered3["deploy"].scope == SkillScope.USER
    assert discovered3["deploy"].source == SkillSource.AGENTS
    assert reg3.shadows_for("deploy") == ()
    assert scan_calls == 3


def test_discover_skills_logs_shadow_collisions_once_on_change(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture,
) -> None:
    home = tmp_path / "home"
    workspace = tmp_path / "workspace"
    home.mkdir()
    workspace.mkdir()
    monkeypatch.setattr(Path, "home", lambda: home)
    SkillRegistry.clear_cache()

    _write_skill(workspace, ".agents", "deploy", description="WS deploy.")
    _write_skill(home, ".agents", "deploy", description="User deploy.")

    caplog.set_level("DEBUG", logger="harness.skills.registry")

    # First discovery logs INFO with structured fields
    SkillRegistry().discover_skills(workspace)
    info_records = [r for r in caplog.records if r.levelname == "INFO" and getattr(r, "event", None) == "skill_shadowed"]
    assert len(info_records) == 1
    assert getattr(info_records[0], "skill_name") == "deploy"
    assert getattr(info_records[0], "winner") == {"scope": "workspace", "source": "agents"}
    assert getattr(info_records[0], "shadows") == [{"scope": "user", "source": "agents"}]

    # Second identical discovery does NOT emit INFO again (only DEBUG)
    caplog.clear()
    SkillRegistry().discover_skills(workspace)
    assert [r for r in caplog.records if r.levelname == "INFO"] == []
    debug_records = [r for r in caplog.records if r.levelname == "DEBUG" and getattr(r, "event", None) == "skill_shadowed"]
    assert len(debug_records) == 1

    # Disabling workspace copy clears collision; re-enabling logs INFO again
    caplog.clear()
    SkillRegistry().discover_skills(
        workspace,
        disabled_skills={("deploy", SkillScope.WORKSPACE, SkillSource.AGENTS)},
    )
    assert [r for r in caplog.records if getattr(r, "event", None) == "skill_shadowed"] == []

    SkillRegistry().discover_skills(workspace)
    relogged = [r for r in caplog.records if r.levelname == "INFO" and getattr(r, "event", None) == "skill_shadowed"]
    assert len(relogged) == 1


def test_get_skills_reports_shadows_and_clears_when_disabled(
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
    SkillRegistry.clear_cache()

    _write_skill(workspace, ".agents", "deploy", description="WS deploy.")
    _write_skill(home, ".agents", "deploy", description="User deploy.")
    _write_skill(workspace, ".agents", "lint", description="Lint.")

    with TestClient(create_app()) as client:
        from harness.settings.workspace import WorkspaceSettings, WorkspaceSettingsStore

        WorkspaceSettingsStore(data_dir).save(
            workspace, WorkspaceSettings(trust_workspace_skills=True),
        )
        session = client.app.state.sessions.create(workspace=str(workspace))

        # Before disabling: workspace deploy shadows user/agents; lint has empty shadows
        resp = client.get("/skills", params={"session_id": session.id})
        assert resp.status_code == 200
        by_name = {item["name"]: item for item in resp.json()}
        assert by_name["deploy"]["scope"] == "workspace"
        assert by_name["deploy"]["shadows"] == [{"scope": "user", "source": "agents"}]
        assert by_name["lint"]["shadows"] == []

        # include_disabled=true also attaches shadows to the active winner
        inc_resp = client.get("/skills", params={"session_id": session.id, "include_disabled": "true"})
        assert inc_resp.status_code == 200
        inc_by_key = {(i["name"], i["scope"], i["source"]): i for i in inc_resp.json()}
        assert inc_by_key[("deploy", "workspace", "agents")]["shadows"] == [{"scope": "user", "source": "agents"}]
        assert inc_by_key[("deploy", "workspace", "agents")]["disabled"] is False

        # Disable workspace/agents deploy -> promotes user/agents deploy and clears shadows
        transcript = client.app.state.sessions.open_transcript(session.id)
        SessionSettingsStore(data_dir).save(
            transcript,
            SessionSettings(
                disabled_skills=[
                    {"name": "deploy", "scope": "workspace", "source": "agents"},
                ],
            ),
        )

        resp_after = client.get("/skills", params={"session_id": session.id})
        assert resp_after.status_code == 200
        by_name_after = {item["name"]: item for item in resp_after.json()}
        assert by_name_after["deploy"]["scope"] == "user"
        assert by_name_after["deploy"]["shadows"] == []

        # include_disabled=true shows both promoted user copy (enabled, no shadows) and disabled workspace copy (disabled, no shadows)
        inc_after = client.get("/skills", params={"session_id": session.id, "include_disabled": "true"})
        assert inc_after.status_code == 200
        inc_after_by_key = {(i["name"], i["scope"], i["source"]): i for i in inc_after.json()}
        assert inc_after_by_key[("deploy", "user", "agents")]["disabled"] is False
        assert inc_after_by_key[("deploy", "user", "agents")]["shadows"] == []
        assert inc_after_by_key[("deploy", "workspace", "agents")]["disabled"] is True
        assert inc_after_by_key[("deploy", "workspace", "agents")]["shadows"] == []
