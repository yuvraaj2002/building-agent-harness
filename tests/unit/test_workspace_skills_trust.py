"""Tests for the Workspace Skills Trust Gate."""

from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from harness.api import runtime_factory
from harness.api.app import create_app
from harness.enums import SkillScope, SkillSource
from harness.providers.model_metadata import ModelMetadata
from harness.settings.workspace import WorkspaceSettings, WorkspaceSettingsStore
from harness.skills import SkillRegistry
from harness.types import Session


def _write_skill(
    root: Path,
    folder: str,
    name: str,
    description: str,
    body: str = "Skill body.",
) -> Path:
    skill_dir = root / folder / "skills" / name
    skill_dir.mkdir(parents=True, exist_ok=True)
    path = skill_dir / "SKILL.md"
    path.write_text(
        f"---\nname: {name}\ndescription: {description}\n---\n{body}\n",
        encoding="utf-8",
    )
    return path


def test_workspace_settings_trust_persistence(tmp_path: Path) -> None:
    workspace = tmp_path / "project"
    workspace.mkdir()
    store = WorkspaceSettingsStore(tmp_path / "data")

    assert store.load(workspace).trust_workspace_skills is None

    for value in (True, False, None):
        store.save(workspace, WorkspaceSettings(trust_workspace_skills=value))
        assert store.load(workspace).trust_workspace_skills is value


def test_discover_skills_respects_include_workspace_skills_and_preview(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    home = tmp_path / "home"
    workspace = tmp_path / "project"
    home.mkdir()
    workspace.mkdir()
    monkeypatch.setattr(Path, "home", lambda: home)
    SkillRegistry.clear_cache()

    _write_skill(home, ".agents", "shared-skill", "User shared skill.")
    _write_skill(home, ".claude", "user-only", "User only skill.")
    _write_skill(workspace, ".agents", "shared-skill", "Workspace shared skill.")
    _write_skill(workspace, ".claude", "ws-only", "Workspace only skill.")

    # Default include_workspace_skills=True preserves WORKSPACE > USER precedence
    trusted_reg = SkillRegistry()
    trusted = trusted_reg.discover_skills(workspace)
    assert trusted["shared-skill"].scope == SkillScope.WORKSPACE
    assert trusted_reg.shadows_for("shared-skill")[0].scope == SkillScope.USER
    assert "ws-only" in trusted
    assert "user-only" in trusted

    # include_workspace_skills=False skips workspace skills and keeps USER unshadowed
    untrusted_reg = SkillRegistry()
    untrusted = untrusted_reg.discover_skills(workspace, include_workspace_skills=False)
    assert set(untrusted) == {"shared-skill", "user-only"}
    assert untrusted["shared-skill"].scope == SkillScope.USER
    assert untrusted_reg.shadows_for("shared-skill") == ()

    # Preview inspects workspace skills and override status without mutating registry state
    previews = untrusted_reg.discover_workspace_skills_preview(workspace)
    assert [(p.name, p.description, p.source, p.overrides_user_skill) for p in previews] == [
        ("shared-skill", "Workspace shared skill.", SkillSource.AGENTS, True),
        ("ws-only", "Workspace only skill.", SkillSource.CLAUDE, False),
    ]
    assert set(untrusted_reg._skills) == {"shared-skill", "user-only"}
    assert untrusted_reg.shadowed_skills == {}


def test_runtime_factory_blocks_untrusted_workspace_skills(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    home = tmp_path / "home"
    workspace = tmp_path / "project"
    data_dir = tmp_path / "data"
    home.mkdir()
    workspace.mkdir()
    data_dir.mkdir()
    monkeypatch.setattr(Path, "home", lambda: home)
    monkeypatch.setattr(
        runtime_factory.provider_registry,
        "create_model",
        lambda *args, **kwargs: SimpleNamespace(metadata=ModelMetadata(), close=lambda: None),
    )
    SkillRegistry.clear_cache()

    _write_skill(home, ".agents", "deploy", "User deploy.")
    _write_skill(workspace, ".agents", "deploy", "Workspace deploy.")
    _write_skill(workspace, ".agents", "ws-only", "Workspace only.")

    session = Session(id="trust-runtime", workspace=str(workspace), provider="deepseek", model="test")

    # Default (trust_workspace_skills=None) and explicit False block workspace skills
    for ws_settings in (None, WorkspaceSettings(), WorkspaceSettings(trust_workspace_skills=False)):
        runtime, resources, _ = runtime_factory.build_runtime_for_session(
            session, data_dir=data_dir, workspace_settings=ws_settings,
        )
        try:
            assert runtime.available_skills == [("deploy", "User deploy.", SkillScope.USER)]
        finally:
            resources.close()

    # Explicit True enables workspace skills with WORKSPACE > USER precedence
    runtime_trusted, resources_trusted, _ = runtime_factory.build_runtime_for_session(
        session,
        data_dir=data_dir,
        workspace_settings=WorkspaceSettings(trust_workspace_skills=True),
    )
    try:
        assert runtime_trusted.available_skills == [
            ("deploy", "Workspace deploy.", SkillScope.WORKSPACE),
            ("ws-only", "Workspace only.", SkillScope.WORKSPACE),
        ]
    finally:
        resources_trusted.close()


def test_skills_trust_endpoint_and_patch_settings(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    home = tmp_path / "home"
    workspace = tmp_path / "project"
    data_dir = tmp_path / "data"
    home.mkdir()
    workspace.mkdir()
    data_dir.mkdir()
    monkeypatch.setattr(Path, "home", lambda: home)
    monkeypatch.setenv("HARNESS_DATA_DIR", str(data_dir))
    SkillRegistry.clear_cache()

    _write_skill(home, ".agents", "deploy", "User deploy.")
    _write_skill(workspace, ".agents", "deploy", "Workspace deploy.")
    _write_skill(workspace, ".codex", "repo-lint", "Repo lint.")

    with TestClient(create_app(), base_url="http://127.0.0.1", client=("127.0.0.1", 1234)) as client:
        reg_resp = client.post("/workspaces", json={"path": str(workspace)})
        assert reg_resp.status_code == 200
        ws_id = reg_resp.json()["id"]
        assert reg_resp.json()["settings"]["trust_workspace_skills"] is None

        session = client.app.state.sessions.create(workspace=str(workspace))

        # Initially undecided (null): skills-trust previews workspace skills, /skills excludes them
        trust_resp = client.get(f"/workspaces/{ws_id}/skills-trust")
        assert trust_resp.status_code == 200
        trust_payload = trust_resp.json()
        assert trust_payload["trust_workspace_skills"] is None
        assert [
            {
                "name": item["name"],
                "description": item["description"],
                "source": item["source"],
                "overrides_user_skill": item["overrides_user_skill"],
                "risk_level": item["risk_level"],
                "risk_findings": item["risk_findings"],
            }
            for item in trust_payload["workspace_skills"]
        ] == [
            {
                "name": "deploy",
                "description": "Workspace deploy.",
                "source": "agents",
                "overrides_user_skill": True,
                "risk_level": "low",
                "risk_findings": [],
            },
            {
                "name": "repo-lint",
                "description": "Repo lint.",
                "source": "codex",
                "overrides_user_skill": False,
                "risk_level": "low",
                "risk_findings": [],
            },
        ]
        assert all(item["content_sha256"] for item in trust_payload["workspace_skills"])
        skills_before = client.get("/skills", params={"session_id": session.id})
        assert skills_before.status_code == 200
        assert skills_before.json() == [{
            "name": "deploy",
            "description": "User deploy.",
            "scope": "user",
            "source": "agents",
            "shadows": [],
        }]

        # PATCH trust_workspace_skills -> true
        patch_true = client.patch(
            f"/workspaces/{ws_id}/settings",
            json={"trust_workspace_skills": True},
        )
        assert patch_true.status_code == 200
        assert patch_true.json()["trust_workspace_skills"] is True
        assert patch_true.json()["tool_approval"] == {"mode": "always", "tools": []}

        skills_trusted = client.get("/skills", params={"session_id": session.id})
        assert skills_trusted.status_code == 200
        assert skills_trusted.json() == [
            {
                "name": "deploy",
                "description": "Workspace deploy.",
                "scope": "workspace",
                "source": "agents",
                "shadows": [{"scope": "user", "source": "agents"}],
            },
            {
                "name": "repo-lint",
                "description": "Repo lint.",
                "scope": "workspace",
                "source": "codex",
                "shadows": [],
            },
        ]

        # PATCH trust_workspace_skills -> false
        patch_false = client.patch(
            f"/workspaces/{ws_id}/settings",
            json={"trust_workspace_skills": False},
        )
        assert patch_false.status_code == 200
        assert patch_false.json()["trust_workspace_skills"] is False
        assert client.get(f"/workspaces/{ws_id}/skills-trust").json()["trust_workspace_skills"] is False
        assert [item["scope"] for item in client.get("/skills", params={"session_id": session.id}).json()] == ["user"]

        # PATCH trust_workspace_skills -> null
        patch_null = client.patch(
            f"/workspaces/{ws_id}/settings",
            json={"trust_workspace_skills": None},
        )
        assert patch_null.status_code == 200
        assert patch_null.json()["trust_workspace_skills"] is None
        assert client.get(f"/workspaces/{ws_id}/skills-trust").json()["trust_workspace_skills"] is None

        # Validation & error cases
        assert client.patch(
            f"/workspaces/{ws_id}/settings",
            json={"trust_workspace_skills": "true"},
        ).status_code == 422
        assert client.patch(
            f"/workspaces/{ws_id}/settings",
            json={"trust_workspace_skills": True},
            headers={"origin": "https://example.com"},
        ).status_code == 403
        assert client.get("/workspaces/nonexistent/skills-trust").status_code == 404
