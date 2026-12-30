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
