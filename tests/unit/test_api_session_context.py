from fastapi.testclient import TestClient
import pytest

from harness.api.app import create_app
from harness.providers import DEFAULT_MODEL
from harness.types.context import ContextSnapshot


@pytest.fixture
def app(tmp_path, monkeypatch):
    monkeypatch.setenv("HARNESS_DB_PATH", str(tmp_path / "sessions.db"))
    return create_app()


def test_missing_session_returns_404(app):
    with TestClient(app) as client:
        response = client.get("/sessions/missing/context")
    assert response.status_code == 404


def test_unmeasured_session_reports_cumulative_usage_without_guessing_capacity(app):
    with TestClient(app) as client:
        session = app.state.sessions.create(model=DEFAULT_MODEL)
        response = client.get(f"/sessions/{session.id}/context")
        assert response.status_code == 200
        assert response.json() == {
            "context_window": None,
            "cumulative_input_tokens": 0,
            "cumulative_output_tokens": 0,
            "model": DEFAULT_MODEL,
            "compaction_suggested": None,
        }
        assert client.app.state.sessions.get(session.id) == session


@pytest.mark.parametrize("measurement,window,count,output,suggested", [
    ("preflight", 32768, 26215, 0, True),
    ("last_call", 16384, 4000, 96, False),
])
def test_context_summary_uses_saved_capacity_and_cumulative_usage(app, measurement, window, count, output, suggested):
    with TestClient(app):
        session = app.state.sessions.create(model=DEFAULT_MODEL)
        session.add_usage(input_tokens=1_000_000, output_tokens=20_000)
        session.context = ContextSnapshot(
            model=DEFAULT_MODEL, input_tokens=count, output_tokens=output,
            context_window=window, threshold_tokens=window * 80 // 100 + 1, measurement=measurement,
            compaction_required=suggested, reason="occupancy_threshold" if suggested else None,
        )
        app.state.sessions.save(session)
    with TestClient(create_app()) as client:
        response = client.get(f"/sessions/{session.id}/context")
        assert response.status_code == 200
        assert response.json() == {
            "context_window": window,
            "cumulative_input_tokens": 1_000_000,
            "cumulative_output_tokens": 20_000,
            "model": DEFAULT_MODEL,
            "compaction_suggested": suggested,
        }
        assert client.app.state.sessions.get(session.id) == session
