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


def test_skills_search_status_returns_counts_and_mode(
    tmp_path: Path, monkeypatch,
) -> None:
    import importlib.util
    import time
    from harness.settings.session import SessionSettings, SessionSettingsStore
    from harness.settings.workspace import WorkspaceSettings, WorkspaceSettingsStore
    from harness.skills import SkillRegistry
    from harness.skills.embeddings import (
        DEFAULT_EMBEDDING_MODEL_ID,
        _pack_vector,
        get_embedding_index,
        skill_content_hash,
    )

    monkeypatch.setattr(Path, "home", lambda: tmp_path / "home")
    SkillRegistry.clear_cache()

    project = tmp_path / "project"
    skills_spec = [
        ("alpha-skill", "First skill description that is long enough to consume catalog budget.", False),
        ("beta-skill", "Second skill description that is long enough to consume catalog budget.", False),
        ("gamma-skill", "Third skill description that is long enough to consume catalog budget.", False),
        ("hidden-skill", "Model invocation disabled skill.", True),
    ]
    for name, desc, disabled in skills_spec:
        skill_dir = project / ".agents" / "skills" / name
        skill_dir.mkdir(parents=True)
        extra = "disable-model-invocation: true\n" if disabled else ""
        (skill_dir / "SKILL.md").write_text(
            f"---\nname: {name}\ndescription: {desc}\n{extra}---\nBody.\n",
            encoding="utf-8",
        )

    with TestClient(create_app()) as client:
        data_root = client.app.state.sessions.data_root
        WorkspaceSettingsStore(data_root).save(
            project,
            WorkspaceSettings(trust_workspace_skills=True, max_skill_catalog_chars=200),
        )
        session = client.app.state.sessions.create(workspace=str(project))

        # Pre-populate one embedding row in SQLite without calling enqueue_missing.
        index = get_embedding_index(data_root)
        h = skill_content_hash("alpha-skill", "First skill description that is long enough to consume catalog budget.")
        with index._db_lock:
            assert index._conn is not None
            index._conn.execute(
                "INSERT OR REPLACE INTO skill_embeddings "
                "(model_id, content_hash, dims, vector, updated_at) VALUES (?, ?, ?, ?, ?)",
                (DEFAULT_EMBEDDING_MODEL_ID, h, 2, _pack_vector([1.0, 0.0]), time.time()),
            )
            index._conn.commit()

        monkeypatch.setattr(importlib.util, "find_spec", lambda name: object() if name == "fastembed" else None)
        resp = client.get("/skills/search-status", params={"session_id": session.id})
        assert resp.status_code == 200
        payload = resp.json()
        assert payload["search_mode"] == "hybrid"
        assert payload["model_id"] == DEFAULT_EMBEDDING_MODEL_ID
        assert payload["fastembed_available"] is True
        assert payload["total_model_invocable"] == 3
        assert payload["indexed_count"] == 1
        assert payload["pending_count"] == 0
        assert payload["catalog_count"] > 0
        assert payload["omitted_count"] > 0
        assert payload["catalog_count"] + payload["omitted_count"] == 3

        # Session override to keyword + fastembed unavailable.
        transcript = client.app.state.sessions.open_transcript(session.id)
        SessionSettingsStore(data_root).save(transcript, SessionSettings(skill_search_mode="keyword"))
        monkeypatch.setattr(importlib.util, "find_spec", lambda name: None)

        resp2 = client.get("/skills/search-status", params={"session_id": session.id})
        assert resp2.status_code == 200
        payload2 = resp2.json()
        assert payload2["search_mode"] == "keyword"
        assert payload2["fastembed_available"] is False

        # Missing session returns 404.
        assert client.get("/skills/search-status", params={"session_id": "nonexistent"}).status_code == 404
