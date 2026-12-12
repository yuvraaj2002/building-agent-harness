from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from harness.api.app import create_app


def test_skills_returns_only_configured_metadata_and_tracks_removals(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    directory = tmp_path / "summarize-notes"
    directory.mkdir()
    skill_file = directory / "SKILL.md"
    skill_file.write_text(
        "---\nname: summarize-notes\ndescription: Summarize notes.\n---\nPrivate instructions.\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("HARNESS_SKILLS_DIR", str(tmp_path))

    with TestClient(create_app()) as client:
        response = client.get("/skills")
        assert response.status_code == 200
        assert response.json() == [{"name": "summarize-notes", "description": "Summarize notes."}]
        skill_file.unlink()
        assert client.get("/skills").json() == []
        monkeypatch.delenv("HARNESS_SKILLS_DIR")
        assert client.get("/skills").json() == []
