from fastapi.testclient import TestClient
import pytest

from harness.api.app import create_app
from harness.types.context import ContextSnapshot


@pytest.fixture
def app(tmp_path, monkeypatch):
    monkeypatch.setenv("HARNESS_DB_PATH", str(tmp_path / "sessions.db"))
    return create_app()


def test_missing_session_returns_404(app):
    with TestClient(app) as client:
        response = client.get("/sessions/missing/context")
    assert response.status_code == 404


def test_unmeasured_session_does_not_claim_zero_usage(app):
    with TestClient(app) as client:
        session = app.state.sessions.create(model="test")
        response = client.get(f"/sessions/{session.id}/context")
        assert response.status_code == 200
        assert response.json() == {
            "session_id": session.id, "status": "unmeasured", "context": None,
        }
        assert client.app.state.sessions.get(session.id) == session


@pytest.mark.parametrize("measurement,window,count,output", [
    ("preflight", 32768, 26215, 0),
    ("last_call", 16384, 4000, 96),
])
def test_saved_context_survives_restart_and_is_not_cumulative(app, measurement, window, count, output):
    with TestClient(app):
        session = app.state.sessions.create(model="test")
        session.input_tokens = 1_000_000
        session.context = ContextSnapshot(
            model="test", input_tokens=count, output_tokens=output,
            context_window=window, threshold_tokens=window * 80 // 100 + 1, measurement=measurement,
        )
        app.state.sessions.save(session)
    with TestClient(create_app()) as client:
        response = client.get(f"/sessions/{session.id}/context")
        assert response.status_code == 200
        body = response.json()
        assert body["status"] == "last_measured"
        assert body["context"] == session.context.model_dump(mode="json")
        assert body["context"]["used_tokens"] == count + output
        assert body["context"]["occupancy_percent"] == pytest.approx(100 * (count + output) / window)
        assert client.app.state.sessions.get(session.id) == session
