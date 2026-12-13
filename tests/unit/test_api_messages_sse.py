import json
import subprocess

import httpx
import pytest

from fastapi.testclient import TestClient

from harness.api.app import create_app
from harness.providers import DEFAULT_MODEL


@pytest.fixture
def workspace_request(sample_workspace):
    repo = sample_workspace
    for args in (["init"], ["add", "."], ["-c", "user.name=Test", "-c", "user.email=test@example.com", "commit", "-m", "fixture"]):
        subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True)
    sha = subprocess.check_output(["git", "-C", str(repo), "rev-parse", "HEAD"]).decode().strip()
    return {"repo": str(repo), "baseline_sha": sha}


def mock_preflight(monkeypatch, count):
    from harness.providers import OllamaModel
    from harness.types.context import ContextSnapshot

    def preflight(self, messages, on_context):
        required = count >= 26215
        on_context(ContextSnapshot(
            model=self.model, input_tokens=count, context_window=32768, threshold_tokens=26215,
            compaction_required=required, reason="occupancy_threshold" if required else None,
        ))
        return required

    monkeypatch.setattr(OllamaModel, "preflight", preflight)


@pytest.fixture
def ollama_http(monkeypatch):
    """Exercise the real Ollama adapter with test-only HTTP response fixtures."""
    from harness.providers import OllamaModel

    requests = []
    mock_preflight(monkeypatch, 12)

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


def test_post_message_streams_tool_loop(ollama_http, workspace_request) -> None:
    app = create_app()

    with TestClient(app) as client:
        created = client.post(
            "/sessions",
            json=workspace_request,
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
        names = [name for name, _ in events if name != "context_updated"]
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
        assert ollama_http[0]["model"] == DEFAULT_MODEL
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


def test_post_message_409_when_busy() -> None:
    app = create_app()

    with TestClient(app) as client:
        created = client.post("/sessions", json={"model": DEFAULT_MODEL})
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


def test_post_message_404() -> None:
    app = create_app()

    with TestClient(app) as client:
        response = client.post(
            "/sessions/missing/messages",
            json={"content": "hello"},
        )
        assert response.status_code == 404


def test_budget_event_and_skipped_proposals_persist(ollama_http, workspace_request) -> None:
    with TestClient(create_app()) as client:
        sid = client.post("/sessions", json=workspace_request).json()["id"]
        response = client.post(f"/sessions/{sid}/messages", json={"content": "files?", "max_steps": 1})
        events = _parse_sse(response.text)
        assert [name for name, _ in events if name != "context_updated"] == ["run_started", "budget_exhausted", "done"]
        assert events[-1][1]["status"] == "budget_exhausted"
        skipped = next(data for name, data in events if name == "budget_exhausted")["skipped_tool_calls"]
        assert skipped == [{"id": "call_1", "name": "list_files", "arguments": {"path": "."}}]
        messages = client.get(f"/sessions/{sid}").json()["messages"]
        assert messages[-2]["skipped_tool_calls"] == skipped
        assert not any(m["role"] == "tool" for m in messages)
        assert "not executed" in messages[-1]["content"]
        recorded = transcript_records(client.app, {"id": sid, **client.get(f"/sessions/{sid}").json()})
        assert recorded[-1].payload["status"] == "budget_exhausted"
        proposal = next(e.payload["message"] for e in recorded if e.type == "assistant_message")
        assert proposal["tool_calls"] == []
        assert proposal["skipped_tool_calls"] == skipped
        # A later turn gets a fresh budget and a complete tool/result exchange.
        followup = client.post(f"/sessions/{sid}/messages", json={"content": "try again", "max_steps": 2})
        assert _parse_sse(followup.text)[-1][1]["status"] == "ok"


def test_invalid_step_limits_are_rejected() -> None:
    with TestClient(create_app()) as client:
        sid = client.post("/sessions", json={"model": DEFAULT_MODEL}).json()["id"]
        for value in (0, -1, True, 1.5, "2"):
            response = client.post(f"/sessions/{sid}/messages", json={"content": "hello", "max_steps": value})
            assert response.status_code == 422


def test_run_timeout_stream_persistence_and_busy_until_operation_finishes(monkeypatch) -> None:
    import threading
    import time
    from harness.runtime import AgentRuntime
    from harness.tools import build_default_registry
    from harness.types import Message
    from harness.enums import RoleEnum

    release = threading.Event()
    unlocked = threading.Event()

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
        sid = client.post("/sessions", json={"model": DEFAULT_MODEL}).json()["id"]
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
            recorded = transcript_records(client.app, {"id": sid})
            assert recorded[-1].payload["status"] == "run_timeout"
            assert any(e.type == "assistant_message" and e.payload["message"]["stop_reason"] == "run_timeout" for e in recorded)
            assert not any(m["content"] == "too late" for m in messages)
            assert client.post(f"/sessions/{sid}/messages", json={"content": "overlap"}).status_code == 409
            # Timed-out operations still finishing also block deletion.
            assert client.delete(f"/sessions/{sid}").status_code == 409
        finally:
            release.set()
            assert unlocked.wait(1)
        assert store.begin_run(sid)
        original_end_run(sid)


def test_invalid_run_deadlines_rejected() -> None:
    with TestClient(create_app()) as client:
        sid = client.post("/sessions", json={"model": DEFAULT_MODEL}).json()["id"]
        for value in (0, -1, True, "2"):
            response = client.post(f"/sessions/{sid}/messages", json={"content": "go", "max_run_seconds": value})
            assert response.status_code == 422


def test_usage_persists_when_a_later_model_call_fails(monkeypatch, workspace_request) -> None:
    from harness.enums import RoleEnum
    from harness.providers import OllamaModel
    from harness.types import Message, TokenUsage, ToolCall

    calls = 0

    def generate(self, messages, *, on_token=None):
        nonlocal calls
        calls += 1
        if calls == 2:
            raise RuntimeError("provider unavailable")
        return Message(role=RoleEnum.ASSISTANT, tool_calls=[ToolCall(id="one", name="list_files", arguments={"path": "."})],
                       usage=TokenUsage(input_tokens=10, output_tokens=2))

    mock_preflight(monkeypatch, 10)
    monkeypatch.setattr(OllamaModel, "generate", generate)
    with TestClient(create_app()) as client:
        sid = client.post("/sessions", json=workspace_request).json()["id"]
        response = client.post(f"/sessions/{sid}/messages", json={"content": "go"})
        done = _parse_sse(response.text)[-1][1]
        assert done["status"] == "error"
        assert done["usage"]["total_tokens"] == 12
        assert done["usage"]["complete"] is False
        session = client.get(f"/sessions/{sid}").json()
        assert session["input_tokens"] == 10
        assert session["output_tokens"] == 2
        assert session["messages"][1]["run_usage"]["partial"] is True
        recorded = transcript_records(client.app, session)
        assert [e.type for e in recorded][-2:] == ["error", "done"]
        assert "provider unavailable" in recorded[-2].payload["message"]


def transcript_records(app, session):
    from harness.session_events.transcript import Transcript

    path = app.state.transcripts.session_path(
        workspace_root=session.get("source_repo") or session.get("workspace"), session_id=session["id"],
    )
    return Transcript(path).read_events()


def test_transcript_contains_complete_tool_loop_and_terminal_usage(ollama_http, workspace_request):
    app = create_app()
    with TestClient(app) as client:
        session = client.post("/sessions", json=workspace_request).json()
        response = client.post(f"/sessions/{session['id']}/messages", json={"content": "files?"})
        assert _parse_sse(response.text)[-1][1]["status"] == "ok"
        records = transcript_records(app, session)
        assert sum(e.type == "context_updated" for e in records) == 4
        records = [e for e in records if e.type != "context_updated"]
        assert [e.type for e in records] == [
            "session_started", "user_message", "run_started", "assistant_message",
            "tool_call", "tool_result", "assistant_message", "message_updated", "session_updated", "done",
        ]
        run_id = records[-1].run_id
        assert all(e.run_id == run_id and e.session_id == session["id"] for e in records[1:])
        proposal = records[3].payload["message"]
        assert proposal["tool_calls"][0]["arguments"] == {"path": "."}
        assert records[4].tool_call_id == records[5].tool_call_id == "call_1"
        assert records[5].payload["message"]["role"] == "tool"
        assert records[-3].payload["message"]["run_usage"]["total_tokens"] == 32
        assert records[-2].payload["input_tokens"] == 24
        assert records[-2].payload["output_tokens"] == 8
        assert records[-1].payload["usage"]["total_tokens"] == 32
        # Reconstruct message snapshots by index, including finalization updates.
        restored = {}
        for record in records:
            if "message_index" in record.payload:
                restored[record.payload["message_index"]] = record.payload["message"]
        persisted = client.get(f"/sessions/{session['id']}").json()
        assert list(restored.values()) == persisted["messages"]

    with TestClient(create_app()) as client:
        reopened = client.get(f"/sessions/{session['id']}")
        assert reopened.status_code == 200
        assert reopened.json() == persisted
        assert len(ollama_http) == 2


def test_interrupted_tool_call_reopens_without_redispatch(monkeypatch, workspace_request):
    from harness.enums import RoleEnum
    from harness.providers import OllamaModel
    from harness.session_events.events import SessionEvent, SessionEventType
    from harness.tools import ToolRegistry
    from harness.types import Message, TokenUsage, ToolCall

    calls = []

    def generate(self, messages, *, on_token=None):
        calls.append(messages)
        return Message(
            role=RoleEnum.ASSISTANT, content="Resumed without repeating the tool.",
            usage=TokenUsage(input_tokens=10, output_tokens=4),
        )

    def unexpected_execution(*args, **kwargs):
        pytest.fail("Reopening or continuing a session dispatched an interrupted tool")

    mock_preflight(monkeypatch, 10)
    monkeypatch.setattr(OllamaModel, "generate", generate)
    monkeypatch.setattr(ToolRegistry, "execute", unexpected_execution)

    with TestClient(create_app()) as client:
        session = client.post("/sessions", json=workspace_request).json()
        session_id = session["id"]
        transcript = client.app.state.transcripts.open_session(
            workspace_root=session["source_repo"], session_id=session_id,
        )
        completed = ToolCall(id="recorded", name="list_files", arguments={"path": "."})
        interrupted = ToolCall(id="interrupted", name="list_files", arguments={"path": "missing"})
        user = Message(role=RoleEnum.USER, content="List files")
        assistant = Message(role=RoleEnum.ASSISTANT, tool_calls=[completed, interrupted])
        result = Message(role=RoleEnum.TOOL, name="list_files", content='{"entries":["main.py"]}')
        for kind, payload in (
            (SessionEventType.USER_MESSAGE, {"message_index": 0, "message": user.model_dump(mode="json")}),
            (SessionEventType.RUN_STARTED, {}),
            (SessionEventType.ASSISTANT_MESSAGE, {"message_index": 1, "message": assistant.model_dump(mode="json")}),
            (SessionEventType.TOOL_CALL, completed.model_dump(mode="json")),
            (SessionEventType.TOOL_RESULT, {"message_index": 2, "message": result.model_dump(mode="json")}),
            (SessionEventType.TOOL_CALL, interrupted.model_dump(mode="json")),
        ):
            transcript.append(SessionEvent(
                type=kind, session_id=session_id, run_id="interrupted-run", payload=payload,
            ))

    with TestClient(create_app()) as client:
        reopened = client.get(f"/sessions/{session_id}")
        assert reopened.status_code == 200
        assert reopened.json()["messages"] == [
            message.model_dump(mode="json") for message in (user, assistant, result)
        ]
        assert calls == []
        response = client.post(f"/sessions/{session_id}/messages", json={"content": "Continue"})
        assert _parse_sse(response.text)[-1][1]["status"] == "ok"
        assert len(calls) == 1
        assert calls[0][1].tool_calls == [completed]
        assert calls[0][2] == result
        assert "No result was recorded" in calls[0][1].content


def test_clear_session_discards_conversation_on_reopen(ollama_http, workspace_request):
    with TestClient(create_app()) as client:
        session = client.post("/sessions", json=workspace_request).json()
        session_id = session["id"]
        response = client.post(f"/sessions/{session_id}/messages", json={"content": "List files"})
        assert _parse_sse(response.text)[-1][1]["status"] == "ok"
        assert client.get(f"/sessions/{session_id}").json()["messages"]
        cleared = client.post(f"/sessions/{session_id}/clear")
        assert cleared.status_code == 200
        assert cleared.json()["messages"] == []
        assert cleared.json()["context"] is None
        assert cleared.json()["total_tokens"] == 0
        assert [e.type for e in transcript_records(client.app, session)] == ["session_started"]

    with TestClient(create_app()) as client:
        reopened = client.get(f"/sessions/{session_id}").json()
        assert reopened == cleared.json()
        assert reopened["workspace"] == session["workspace"]


def test_failed_tool_call_recording_prevents_tool_execution(monkeypatch):
    from harness.enums import RoleEnum
    from harness.session_events.transcript import Transcript
    from harness.runtime import AgentRuntime
    from harness.tools import ToolRegistry
    from harness.types import Message, ToolCall, ToolSpec

    executed = []
    class Model:
        def generate(self, messages, *, on_token=None):
            return Message(role=RoleEnum.ASSISTANT, tool_calls=[ToolCall(id="t", name="action", arguments={})])

    def factory(session, **kwargs):
        registry = ToolRegistry()
        registry.register(ToolSpec(name="action", description="action", parameters={}, handler=lambda: executed.append(True)))
        model = Model()
        return AgentRuntime(model, registry, **kwargs), model, registry

    original = Transcript.append
    def fail(self, event):
        if event.type == "tool_call":
            raise OSError("disk full")
        original(self, event)

    monkeypatch.setattr("harness.api.routes.sessions.build_runtime_for_session", factory)
    monkeypatch.setattr(Transcript, "append", fail)
    app = create_app()
    with TestClient(app) as client:
        session = client.post("/sessions", json={}).json()
        response = client.post(f"/sessions/{session['id']}/messages", json={"content": "go"})
        events = _parse_sse(response.text)
        assert executed == []
        assert [name for name, _ in events] == ["run_started", "error", "done"]
        assert events[-2][1]["code"] == "transcript_recording_failed"
        assert events[-1][1]["status"] == "error"
        assert "done" not in [e.type for e in transcript_records(app, session)]
        assert app.state.sessions.begin_run(session["id"])
        app.state.sessions.end_run(session["id"])


def test_recording_finishes_when_response_consumer_disconnects(monkeypatch):
    import asyncio
    import threading
    from harness.api.routes.sessions import post_message
    from harness.api.schemas import CreateMessageRequest
    from harness.enums import RoleEnum
    from harness.runtime import AgentRuntime
    from harness.tools import build_default_registry
    from harness.types import Message

    release = threading.Event()
    unlocked = threading.Event()
    class Model:
        def generate(self, messages, *, on_token=None):
            assert release.wait(2)
            return Message(role=RoleEnum.ASSISTANT, content="completed after disconnect")

    def factory(session, **kwargs):
        model = Model()
        registry = build_default_registry()
        return AgentRuntime(model, registry, **kwargs), model, registry

    monkeypatch.setattr("harness.api.routes.sessions.build_runtime_for_session", factory)
    app = create_app()
    with TestClient(app) as client:
        session = client.post("/sessions", json={}).json()
        store = app.state.sessions
        original_end = store.end_run
        def end_run(sid):
            original_end(sid)
            unlocked.set()
        monkeypatch.setattr(store, "end_run", end_run)
        response = post_message(session["id"], CreateMessageRequest(content="go"), store)
        async def disconnect():
            first = await anext(response.body_iterator)
            assert "run_started" in first
            await response.body_iterator.aclose()
        try:
            asyncio.run(disconnect())
        finally:
            release.set()
        assert unlocked.wait(2)
        records = transcript_records(app, session)
        assert records[-1].type == "done"
        assert records[-1].payload["status"] == "ok"
        assert any(e.type == "assistant_message" and e.payload["message"]["content"] == "completed after disconnect" for e in records)


@pytest.mark.parametrize("failed_type", ["user_message", "done"])
def test_recording_failure_at_run_boundaries(monkeypatch, ollama_http, failed_type, workspace_request):
    from harness.session_events.transcript import Transcript

    original = Transcript.append
    def fail(self, event):
        if event.type == failed_type:
            raise OSError("recording unavailable")
        original(self, event)
    monkeypatch.setattr(Transcript, "append", fail)
    app = create_app()
    with TestClient(app) as client:
        session = client.post("/sessions", json=workspace_request).json()
        response = client.post(f"/sessions/{session['id']}/messages", json={"content": "files?"})
        if failed_type == "user_message":
            assert response.status_code == 500
            assert response.json()["detail"]["code"] == "transcript_recording_failed"
            assert ollama_http == []
            assert client.get(f"/sessions/{session['id']}").json()["messages"] == []
        else:
            assert response.status_code == 200
            events = _parse_sse(response.text)
            assert events[-2][1]["code"] == "transcript_recording_failed"
            assert events[-1][1]["status"] == "error"
        assert "done" not in [e.type for e in transcript_records(app, session)]
        assert app.state.sessions.begin_run(session["id"])
        app.state.sessions.end_run(session["id"])


def test_thinking_reaches_sse_before_model_finishes(monkeypatch):
    import asyncio
    import threading
    from harness.api.routes.sessions import post_message
    from harness.api.schemas import CreateMessageRequest
    from harness.enums import RoleEnum
    from harness.runtime import AgentRuntime
    from harness.tools import build_default_registry
    from harness.types import Message

    release = threading.Event()
    unlocked = threading.Event()
    class Model:
        def generate(self, messages, *, on_token=None):
            on_token("thinking", "Inspecting ")
            on_token("thinking", "the request")
            assert release.wait(3)
            on_token("content", "Answer")
            return Message(role=RoleEnum.ASSISTANT, content="Answer")

    def factory(session, **kwargs):
        model = Model()
        registry = build_default_registry()
        return AgentRuntime(model, registry, **kwargs), model, registry

    monkeypatch.setattr("harness.api.routes.sessions.build_runtime_for_session", factory)
    app = create_app()
    with TestClient(app) as client:
        session = client.post("/sessions", json={}).json()
        store = app.state.sessions
        original_end = store.end_run
        def end_run(sid):
            original_end(sid)
            unlocked.set()
        monkeypatch.setattr(store, "end_run", end_run)
        response = post_message(session["id"], CreateMessageRequest(content="go"), store)
        async def consume():
            iterator = response.body_iterator
            assert "event: run_started" in await anext(iterator)
            first = await anext(iterator)
            second = await anext(iterator)
            assert _parse_sse(first + second) == [
                ("thinking", {"delta": "Inspecting "}),
                ("thinking", {"delta": "the request"}),
            ]
            # Generation is still blocked: thinking has already reached SSE.
            assert not release.is_set()
            release.set()
            tail = "".join([chunk async for chunk in iterator])
            assert _parse_sse(tail)[-1][1]["status"] == "ok"
        try:
            asyncio.run(consume())
        finally:
            release.set()
        assert unlocked.wait(2)
        records = transcript_records(app, session)
        assert not any(e.type == "thinking" or "delta" in e.payload for e in records)
        assert any(e.type == "assistant_message" and e.payload["message"]["content"] == "Answer" for e in records)


@pytest.mark.parametrize(("has_prefix", "fits_after_compaction"), [(False, False), (True, False), (True, True)])
def test_compaction_event_reaches_ui_and_transcript_and_survives_restart(monkeypatch, has_prefix, fits_after_compaction):
    from harness.enums import RoleEnum
    from harness.memory.context_compaction import ContextCompaction
    from harness.memory.context_management import ContextWindow
    from harness.providers import OllamaModel
    from harness.types import Message, TokenUsage

    mock_preflight(monkeypatch, 26215)
    large_preflight = OllamaModel.preflight
    mock_preflight(monkeypatch, 100)
    small_preflight = OllamaModel.preflight

    def preflight(self, messages, on_context):
        compacted = messages[0].role == RoleEnum.SYSTEM
        check = small_preflight if compacted and fits_after_compaction else large_preflight
        return check(self, messages, on_context)

    monkeypatch.setattr(OllamaModel, "preflight", preflight)

    def summarize(self, messages, *, response_schema=None, **kwargs):
        if response_schema is None:
            assert fits_after_compaction
            system, *history = self.request_body(messages)["messages"]
            assert "Session context summary" in system["content"]
            assert "Earlier request" in system["content"]
            assert [message["content"] for message in history] == ["long history"]
            return Message(role=RoleEnum.ASSISTANT, content="Continued in same run",
                           usage=TokenUsage(input_tokens=100, output_tokens=1))
        assert has_prefix and response_schema is ContextCompaction
        assert "Earlier request" in messages[0].content
        assert "long history" not in messages[0].content
        return ContextCompaction(summarized_through_message_index=1, current_objective="Earlier request")

    monkeypatch.setattr(OllamaModel, "generate", summarize)
    monkeypatch.setattr(OllamaModel, "render_prompt", lambda self, body: body["messages"][1]["content"])
    monkeypatch.setattr(ContextWindow, "count_liquid_prompt", staticmethod(lambda rendered: len(rendered)))
    app = create_app()
    with TestClient(app) as client:
        session = client.post("/sessions", json={"model": "LiquidAI/lfm2.5-1.2b-instruct:latest"}).json()
        prior = []
        if has_prefix:
            prior = [
                Message(role=RoleEnum.USER, content="Earlier request"),
                Message(role=RoleEnum.ASSISTANT, content="Earlier response"),
            ]
            from harness.session_events.events import SessionEvent, SessionEventType

            transcript = app.state.transcripts.open_session(workspace_root=None, session_id=session["id"])
            for index, message in enumerate(prior):
                transcript.append(SessionEvent(
                    type=SessionEventType.USER_MESSAGE if index == 0 else SessionEventType.ASSISTANT_MESSAGE,
                    session_id=session["id"],
                    payload={"message_index": index, "message": message.model_dump(mode="json")},
                ))
        response = client.post(f"/sessions/{session['id']}/messages", json={"content": "long history"})
        events = _parse_sse(response.text)
        result_event = "compaction_completed" if has_prefix else "compaction_failed"
        expected = ["run_started", "context_updated", "compaction_required", "compaction_started", result_event]
        if has_prefix:
            expected.append("context_updated")
            expected += ["context_updated", "assistant"] if fits_after_compaction else ["compaction_required"]
        assert [name for name, _ in events] == [*expected, "done"]
        assert events[-1][1]["status"] == ("ok" if fits_after_compaction else "compaction_required")
        assert events[2][1]["context_window"] == 32768
        assert events[2][1]["threshold_tokens"] == 26215
        assert events[2][1]["reason"] == "occupancy_threshold"
        persisted = client.get(f"/sessions/{session['id']}").json()
        assert persisted["context"]["input_tokens"] == (100 if fits_after_compaction else 26215)
        assert persisted["input_tokens"] == (100 if fits_after_compaction else 0)
        assert persisted["messages"][:len(prior)] == [message.model_dump(mode="json") for message in prior]
        assert persisted["messages"][len(prior)]["content"] == "long history"
        notice = persisted["messages"][len(prior) + 1]
        assert notice["stop_reason"] == "compaction_required"
        assert notice["compaction_preview"] == events[4][1]["message"]
        assert notice["compaction_preview_status"] == ("completed" if has_prefix else "failed")
        if fits_after_compaction:
            assert persisted["messages"][-1]["content"] == "Continued in same run"
        records = transcript_records(app, session)
        result = next(record for record in records if record.type == result_event)
        assert result.payload == events[4][1]
        if has_prefix:
            assert result.payload["summary"]["current_objective"] == "Earlier request"
    with TestClient(create_app()) as client:
        restored = client.get(f"/sessions/{session['id']}").json()
        assert restored["context"] == persisted["context"]
        assert restored["messages"] == persisted["messages"]

        if has_prefix:
            mock_preflight(monkeypatch, 100)
            original_preflight = OllamaModel.preflight
            checked = []

            def preflight(self, messages, on_context):
                checked.append(self.request_body(messages))
                return original_preflight(self, messages, on_context)

            def answer(self, messages, **kwargs):
                body = self.request_body(messages)
                assert body == checked[-1]
                system, *history = body["messages"]
                assert "Session context summary" in system["content"]
                assert "Earlier request" in system["content"]
                assert "Earlier response" not in system["content"]
                expected_history = ["long history"]
                if fits_after_compaction:
                    expected_history.append("Continued in same run")
                assert [message["content"] for message in history] == [*expected_history, "Continue"]
                return Message(
                    role=RoleEnum.ASSISTANT, content="Resumed", usage=TokenUsage(input_tokens=100, output_tokens=1),
                )

            monkeypatch.setattr(OllamaModel, "preflight", preflight)
            monkeypatch.setattr(OllamaModel, "generate", answer)
            response = client.post(f"/sessions/{session['id']}/messages", json={"content": "Continue"})
            assert _parse_sse(response.text)[-1][1]["status"] == "ok", response.text
            resumed = client.get(f"/sessions/{session['id']}").json()
            assert resumed["messages"][:len(restored["messages"])] == restored["messages"]
            assert resumed["messages"][-1]["content"] == "Resumed"


def test_manual_compaction_returns_both_measurements_and_persists_summary(monkeypatch):
    from harness.enums import RoleEnum
    from harness.memory.context_compaction import ContextCompaction
    from harness.memory.context_management import ContextWindow
    from harness.providers import OllamaModel
    from harness.types import Message, TokenUsage
    from harness.types.context import ContextSnapshot

    def preflight(self, messages, on_context):
        count = 80 if messages and messages[0].role == RoleEnum.SYSTEM else 300
        on_context(ContextSnapshot(
            model=self.model, input_tokens=count, context_window=32768, threshold_tokens=26215,
        ))
        return False

    def generate(self, messages, *, response_schema=None, **kwargs):
        if response_schema is ContextCompaction:
            assert "Earlier answer" in messages[0].content
            return ContextCompaction(summarized_through_message_index=1, current_objective="Earlier request")
        if messages[0].role == RoleEnum.SYSTEM:
            assert "Earlier request" in messages[0].content
            assert [message.content for message in messages[1:]] == ["Follow up"]
            count = 80
        else:
            assert [message.content for message in messages] == ["Earlier request"]
            count = 300
        return Message(
            role=RoleEnum.ASSISTANT, content="Earlier answer", usage=TokenUsage(input_tokens=count, output_tokens=1),
        )

    monkeypatch.setattr(OllamaModel, "preflight", preflight)
    monkeypatch.setattr(OllamaModel, "generate", generate)
    monkeypatch.setattr(OllamaModel, "render_prompt", lambda self, body: body["messages"][1]["content"])
    monkeypatch.setattr(ContextWindow, "count_liquid_prompt", staticmethod(len))
    app = create_app()
    with TestClient(app) as client:
        session = client.post("/sessions", json={}).json()
        path = f"/sessions/{session['id']}"
        assert client.post("/sessions/missing/compact").status_code == 404
        assert client.post(f"{path}/compact").status_code == 422
        assert app.state.sessions.begin_run(session["id"])
        try:
            assert client.post(f"{path}/compact").status_code == 409
        finally:
            app.state.sessions.end_run(session["id"])
        assert _parse_sse(client.post(f"{path}/messages", json={"content": "Earlier request"}).text)[-1][1]["status"] == "ok"
        response = client.post(f"{path}/compact")
        assert response.status_code == 200, response.text
        result = response.json()
        assert result["success"] is True
        assert result["before"]["input_tokens"] == 300
        assert result["after"]["input_tokens"] == 80
        assert result["summary"]["summarized_through_message_index"] == 1
        saved = client.get(path).json()
        assert saved["messages"] == result["session"]["messages"]
        assert saved["context"] == result["after"]
        assert [message["role"] for message in saved["messages"]] == ["user", "assistant", "assistant"]
        assert client.post(f"{path}/compact").status_code == 422
        assert _parse_sse(client.post(f"{path}/messages", json={"content": "Follow up"}).text)[-1][1]["status"] == "ok"
