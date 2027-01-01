from pathlib import Path

from fastapi.testclient import TestClient

from harness.api.app import create_app


def test_skills_returns_only_configured_metadata_and_tracks_removals(
    tmp_path: Path, monkeypatch,
) -> None:
    monkeypatch.setattr(Path, "home", lambda: tmp_path / "home")
    project = tmp_path / "project"
    directory = project / ".agents" / "skills" / "summarize-notes"
    directory.mkdir(parents=True)
    skill_file = directory / "SKILL.md"
    skill_file.write_text(
        "---\nname: summarize-notes\ndescription: Summarize notes.\n---\nPrivate instructions.\n",
        encoding="utf-8",
    )
    with TestClient(create_app()) as client:
        from harness.settings.workspace import WorkspaceSettings, WorkspaceSettingsStore

        WorkspaceSettingsStore(client.app.state.sessions.data_root).save(
            project, WorkspaceSettings(trust_workspace_skills=True),
        )
        session = client.app.state.sessions.create(workspace=str(project))
        params = {"session_id": session.id}
        response = client.get("/skills", params=params)
        assert response.status_code == 200
        assert response.json() == [{
            "name": "summarize-notes", "description": "Summarize notes.",
            "scope": "workspace", "source": "agents", "shadows": [],
        }]
        skill_file.unlink()
        assert client.get("/skills", params=params).json() == []


def test_skills_include_disabled_surfaces_oversized_skill_warning(
    tmp_path: Path, monkeypatch,
) -> None:
    from harness.skills import MAX_SKILL_BYTES, SkillRegistry

    monkeypatch.setattr(Path, "home", lambda: tmp_path / "home")
    SkillRegistry.clear_cache()

    project = tmp_path / "project"
    valid_dir = project / ".agents" / "skills" / "valid-skill"
    valid_dir.mkdir(parents=True)
    (valid_dir / "SKILL.md").write_text(
        "---\nname: valid-skill\ndescription: Valid skill.\n---\nBody.\n",
        encoding="utf-8",
    )

    oversized_dir = project / ".agents" / "skills" / "huge-skill"
    oversized_dir.mkdir(parents=True)
    oversized_file = oversized_dir / "SKILL.md"
    oversized_content = (
        "---\nname: huge-skill\ndescription: Too large.\n---\n"
        + ("a" * MAX_SKILL_BYTES)
    )
    oversized_file.write_text(oversized_content, encoding="utf-8")
    expected_size = oversized_file.stat().st_size

    with TestClient(create_app()) as client:
        from harness.settings.workspace import WorkspaceSettings, WorkspaceSettingsStore

        WorkspaceSettingsStore(client.app.state.sessions.data_root).save(
            project, WorkspaceSettings(trust_workspace_skills=True),
        )
        session = client.app.state.sessions.create(workspace=str(project))

        # Default /skills excludes oversized skill (backward compatible)
        default_resp = client.get("/skills", params={"session_id": session.id})
        assert default_resp.status_code == 200
        assert [item["name"] for item in default_resp.json()] == ["valid-skill"]

        # include_disabled=true surfaces oversized skill with warning metadata
        inc_resp = client.get(
            "/skills",
            params={"session_id": session.id, "include_disabled": "true"},
        )
        assert inc_resp.status_code == 200
        by_name = {item["name"]: item for item in inc_resp.json()}
        assert set(by_name) == {"valid-skill", "huge-skill"}
        huge = by_name["huge-skill"]
        assert huge["scope"] == "workspace"
        assert huge["source"] == "agents"
        assert huge["invalid"] is True
        assert huge["oversized"] is True
        assert huge["size_bytes"] == expected_size
        assert huge["max_bytes"] == MAX_SKILL_BYTES
        assert str(MAX_SKILL_BYTES) in huge["reason"]
