from pathlib import Path

from fastapi.testclient import TestClient

from harness.api.app import create_app


def test_create_session_persists_in_sqlite(tmp_path: Path, monkeypatch) -> None:
    db_path = tmp_path / "sessions.db"
    monkeypatch.setenv("HARNESS_DB_PATH", str(db_path))
    app = create_app()

    with TestClient(app) as client:
        response = client.post("/sessions", json={"model": "fake-model"})
        assert response.status_code == 201
        body = response.json()
        assert body["id"]
        assert body["model"] == "fake-model"
        assert body["messages"] == []
        assert body["input_tokens"] == 0
        assert body["output_tokens"] == 0
        assert body["total_tokens"] == 0
        assert db_path.is_file()

        fetched = client.get(f"/sessions/{body['id']}")
        assert fetched.status_code == 200
        assert fetched.json()["id"] == body["id"]
        assert fetched.json()["model"] == "fake-model"


def test_create_session_with_repo(tmp_path: Path, monkeypatch) -> None:
    db_path = tmp_path / "sessions.db"
    repo = tmp_path / "workspace"
    repo.mkdir()
    monkeypatch.setenv("HARNESS_DB_PATH", str(db_path))
    app = create_app()

    with TestClient(app) as client:
        response = client.post(
            "/sessions",
            json={"repo": str(repo), "model": "qwen3:4b"},
        )
        assert response.status_code == 201
        body = response.json()
        assert body["workspace"] == str(repo.resolve())
        assert body["model"] == "qwen3:4b"


def test_create_session_rejects_bad_repo(tmp_path: Path, monkeypatch) -> None:
    db_path = tmp_path / "sessions.db"
    monkeypatch.setenv("HARNESS_DB_PATH", str(db_path))
    app = create_app()

    with TestClient(app) as client:
        response = client.post(
            "/sessions",
            json={"repo": str(tmp_path / "missing")},
        )
        assert response.status_code == 400
        assert "not a directory" in response.json()["detail"]


def test_get_session_not_found(tmp_path: Path, monkeypatch) -> None:
    db_path = tmp_path / "sessions.db"
    monkeypatch.setenv("HARNESS_DB_PATH", str(db_path))
    app = create_app()

    with TestClient(app) as client:
        response = client.get("/sessions/does-not-exist")
        assert response.status_code == 404
