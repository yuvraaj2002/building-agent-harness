from pathlib import Path

from fastapi.testclient import TestClient

from harness.api.app import create_app


def test_health_returns_ok(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("HARNESS_DB_PATH", str(tmp_path / "sessions.db"))
    app = create_app()

    with TestClient(app) as client:
        response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
