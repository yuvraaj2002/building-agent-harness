import json
from pathlib import Path

from fastapi.testclient import TestClient

from harness.api.app import create_app

FIXTURE = Path(__file__).resolve().parents[2] / "fixtures" / "calculator"


def _parse_sse(body: str) -> list[tuple[str, dict]]:
    events: list[tuple[str, dict]] = []
    event_name = "message"
    data_lines: list[str] = []

    def flush() -> None:
        nonlocal event_name, data_lines
        if not data_lines and event_name == "message":
            return
        raw = "\n".join(data_lines)
        payload = json.loads(raw) if raw else {}
        events.append((event_name, payload))
        event_name = "message"
        data_lines = []

    for line in body.splitlines():
        if line.startswith("event:"):
            event_name = line.removeprefix("event:").strip()
        elif line.startswith("data:"):
            data_lines.append(line.removeprefix("data:").strip())
        elif line == "":
            flush()
    flush()
    return events


def test_post_message_streams_tool_loop(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("HARNESS_DB_PATH", str(tmp_path / "sessions.db"))
    app = create_app()

    with TestClient(app) as client:
        created = client.post(
            "/sessions",
            json={"repo": str(FIXTURE), "model": "fake-model"},
        )
        assert created.status_code == 201
        session_id = created.json()["id"]

        response = client.post(
            f"/sessions/{session_id}/messages",
            json={"content": "What files are here?"},
        )
        assert response.status_code == 200
        assert "text/event-stream" in response.headers["content-type"]

        events = _parse_sse(response.text)
        names = [name for name, _ in events]
        assert names[0] == "run_started"
        assert "tool_call" in names
        assert "tool_result" in names
        assert "assistant" in names
        assert names[-1] == "done"
        assert events[-1][1]["status"] == "ok"

        tool_call = next(data for name, data in events if name == "tool_call")
        assert tool_call["name"] == "list_files"

        fetched = client.get(f"/sessions/{session_id}")
        assert fetched.status_code == 200
        roles = [m["role"] for m in fetched.json()["messages"]]
        assert roles[0] == "user"
        assert "assistant" in roles
        assert "tool" in roles


def test_post_message_409_when_busy(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("HARNESS_DB_PATH", str(tmp_path / "sessions.db"))
    app = create_app()

    with TestClient(app) as client:
        created = client.post("/sessions", json={"model": "fake-model"})
        session_id = created.json()["id"]
        store = app.state.sessions
        assert store.begin_run(session_id)

        response = client.post(
            f"/sessions/{session_id}/messages",
            json={"content": "hello"},
        )
        assert response.status_code == 409
        assert response.json()["detail"] == {"error": "run_in_progress"}
        store.end_run(session_id)


def test_post_message_404(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("HARNESS_DB_PATH", str(tmp_path / "sessions.db"))
    app = create_app()

    with TestClient(app) as client:
        response = client.post(
            "/sessions/missing/messages",
            json={"content": "hello"},
        )
        assert response.status_code == 404
