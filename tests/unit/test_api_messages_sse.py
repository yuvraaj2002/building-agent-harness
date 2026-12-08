import json
import shutil
import subprocess

import httpx
import pytest
from pathlib import Path

from fastapi.testclient import TestClient

from harness.api.app import create_app

FIXTURE = Path(__file__).resolve().parents[2] / "fixtures" / "calculator"


def workspace_request(tmp_path):
    repo = tmp_path / "calculator"
    shutil.copytree(FIXTURE, repo)
    for args in (["init"], ["add", "."], ["-c", "user.name=Test", "-c", "user.email=test@example.com", "commit", "-m", "fixture"]):
        subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True)
    sha = subprocess.check_output(["git", "-C", str(repo), "rev-parse", "HEAD"]).decode().strip()
    return {"repo": str(repo), "baseline_sha": sha, "model": "qwen3:4b"}


@pytest.fixture
def ollama_http(monkeypatch):
    """Exercise the real Ollama adapter with test-only HTTP response fixtures."""
    from harness.providers import OllamaModel

    requests = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        requests.append(body)
        if body["messages"][-1]["role"] == "user":
            message = {"role": "assistant", "content": "", "tool_calls": [{
                "id": "call_1", "function": {"name": "list_files", "arguments": {"path": "."}},
            }]}
        else:
            message = {"role": "assistant", "content": "Workspace files inspected."}
        return httpx.Response(200, content=(json.dumps({"message": message, "done": True, "prompt_eval_count": 12, "eval_count": 4}) + "\n").encode())

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        monkeypatch.setattr("harness.api.runtime_factory.OllamaModel",
                            lambda registry, **kwargs: OllamaModel(registry, client=client, **kwargs))
        yield requests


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


def test_post_message_streams_tool_loop(tmp_path: Path, monkeypatch, ollama_http) -> None:
    monkeypatch.setenv("HARNESS_DB_PATH", str(tmp_path / "sessions.db"))
    app = create_app()

    with TestClient(app) as client:
        created = client.post(
            "/sessions",
            json=workspace_request(tmp_path),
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
        assert events[-1][1]["usage"]["input_tokens"] == 24
        assert events[-1][1]["usage"]["output_tokens"] == 8
        assert events[-1][1]["usage"]["total_tokens"] == 32
        assert events[-1][1]["usage"]["complete"] is True

        tool_call = next(data for name, data in events if name == "tool_call")
        assert tool_call["name"] == "list_files"
        assert len(ollama_http) == 2
        assert ollama_http[0]["model"] == "qwen3:4b"
        assert ollama_http[1]["messages"][-1]["role"] == "tool"

        fetched = client.get(f"/sessions/{session_id}")
        assert fetched.status_code == 200
        assert fetched.json()["input_tokens"] == 24
        assert fetched.json()["output_tokens"] == 8
        assert fetched.json()["messages"][-1]["run_usage"]["total_tokens"] == 32
        roles = [m["role"] for m in fetched.json()["messages"]]
        assert roles[0] == "user"
        assert "assistant" in roles
        assert "tool" in roles


def test_post_message_409_when_busy(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("HARNESS_DB_PATH", str(tmp_path / "sessions.db"))
    app = create_app()

    with TestClient(app) as client:
        created = client.post("/sessions", json={"model": "qwen3:4b"})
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


def test_budget_event_and_skipped_proposals_persist(tmp_path: Path, monkeypatch, ollama_http) -> None:
    monkeypatch.setenv("HARNESS_DB_PATH", str(tmp_path / "budget.db"))
    with TestClient(create_app()) as client:
        sid = client.post("/sessions", json=workspace_request(tmp_path)).json()["id"]
        response = client.post(f"/sessions/{sid}/messages", json={"content": "files?", "max_steps": 1})
        events = _parse_sse(response.text)
        assert [name for name, _ in events] == ["run_started", "budget_exhausted", "done"]
        assert events[-1][1]["status"] == "budget_exhausted"
        skipped = events[1][1]["skipped_tool_calls"]
        assert skipped == [{"id": "call_1", "name": "list_files", "arguments": {"path": "."}}]
        messages = client.get(f"/sessions/{sid}").json()["messages"]
        assert messages[-2]["skipped_tool_calls"] == skipped
        assert not any(m["role"] == "tool" for m in messages)
        assert "not executed" in messages[-1]["content"]
        # A later turn gets a fresh budget and a complete tool/result exchange.
        followup = client.post(f"/sessions/{sid}/messages", json={"content": "try again", "max_steps": 2})
        assert _parse_sse(followup.text)[-1][1]["status"] == "ok"


def test_invalid_step_limits_are_rejected(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("HARNESS_DB_PATH", str(tmp_path / "invalid.db"))
    with TestClient(create_app()) as client:
        sid = client.post("/sessions", json={"model": "qwen3:4b"}).json()["id"]
        for value in (0, -1, True, 1.5, "2"):
            response = client.post(f"/sessions/{sid}/messages", json={"content": "hello", "max_steps": value})
            assert response.status_code == 422


def test_run_timeout_stream_persistence_and_busy_until_operation_finishes(tmp_path: Path, monkeypatch) -> None:
    import threading
    import time
    from harness.runtime import AgentRuntime
    from harness.tools import build_default_registry
    from harness.types import Message
    from harness.enums import RoleEnum

    release = threading.Event()
    unlocked = threading.Event()
    monkeypatch.setenv("HARNESS_DB_PATH", str(tmp_path / "deadline.db"))

    class SlowModel:
        def generate(self, messages, *, on_token=None):
            release.wait(3)
            return Message(role=RoleEnum.ASSISTANT, content="too late")

    def factory(session, *, max_steps, max_run_seconds):
        model = SlowModel()
        registry = build_default_registry()
        runtime = AgentRuntime(model, registry, max_steps=max_steps, max_run_seconds=max_run_seconds)
        return runtime, model, registry

    monkeypatch.setattr("harness.api.routes.sessions.build_runtime_for_session", factory)
    with TestClient(create_app()) as client:
        store = client.app.state.sessions
        original_end_run = store.end_run

        def end_run(sid):
            original_end_run(sid)
            unlocked.set()

        monkeypatch.setattr(store, "end_run", end_run)
        sid = client.post("/sessions", json={"model": "qwen3:4b"}).json()["id"]
        try:
            started = time.monotonic()
            response = client.post(f"/sessions/{sid}/messages", json={"content": "go", "max_run_seconds": 0.03})
            assert time.monotonic() - started < 1
            events = _parse_sse(response.text)
            assert [name for name, _ in events] == ["run_started", "run_timeout", "done"]
            assert events[-1][1]["status"] == "run_timeout"
            assert events[1][1]["max_run_seconds"] == 0.03
            messages = client.get(f"/sessions/{sid}").json()["messages"]
            assert messages[-1]["stop_reason"] == "run_timeout"
            assert not any(m["content"] == "too late" for m in messages)
            assert client.post(f"/sessions/{sid}/messages", json={"content": "overlap"}).status_code == 409
            # Timed-out operations still finishing also block deletion.
            assert client.delete(f"/sessions/{sid}").status_code == 409
        finally:
            release.set()
            assert unlocked.wait(1)
        assert store.begin_run(sid)
        original_end_run(sid)


def test_invalid_run_deadlines_rejected(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("HARNESS_DB_PATH", str(tmp_path / "bad-deadline.db"))
    with TestClient(create_app()) as client:
        sid = client.post("/sessions", json={"model": "qwen3:4b"}).json()["id"]
        for value in (0, -1, True, "2"):
            response = client.post(f"/sessions/{sid}/messages", json={"content": "go", "max_run_seconds": value})
            assert response.status_code == 422


def test_usage_persists_when_a_later_model_call_fails(tmp_path: Path, monkeypatch) -> None:
    from harness.enums import RoleEnum
    from harness.providers import OllamaModel
    from harness.types import Message, TokenUsage, ToolCall

    monkeypatch.setenv("HARNESS_DB_PATH", str(tmp_path / "error-usage.db"))
    calls = 0

    def generate(self, messages, *, on_token=None):
        nonlocal calls
        calls += 1
        if calls == 2:
            raise RuntimeError("provider unavailable")
        return Message(role=RoleEnum.ASSISTANT, tool_calls=[ToolCall(id="one", name="list_files", arguments={"path": "."})],
                       usage=TokenUsage(input_tokens=10, output_tokens=2))

    monkeypatch.setattr(OllamaModel, "generate", generate)
    with TestClient(create_app()) as client:
        sid = client.post("/sessions", json=workspace_request(tmp_path)).json()["id"]
        response = client.post(f"/sessions/{sid}/messages", json={"content": "go"})
        done = _parse_sse(response.text)[-1][1]
        assert done["status"] == "error"
        assert done["usage"]["total_tokens"] == 12
        assert done["usage"]["complete"] is False
        session = client.get(f"/sessions/{sid}").json()
        assert session["input_tokens"] == 10
        assert session["output_tokens"] == 2
        assert session["messages"][1]["run_usage"]["partial"] is True
