from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import subprocess
from threading import Event
from time import monotonic, sleep

import pytest
from fastapi.testclient import TestClient

from harness.api.app import create_app
from harness.enums import RoleEnum
from harness.providers import DEFAULT_MODEL
from harness.runtime import AgentRuntime
from harness.session_events.events import SessionEventType
from harness.settings.workspace import ToolApprovalPolicy, WorkspaceSettings, WorkspaceSettingsStore
from harness.tools import ToolRegistry
from harness.types import Message, ToolCall, ToolSpec
from harness.types.context import ContextSnapshot


def session_payload(workspace, client):
    from harness.session_events import workspace_id
    canonical = Path(workspace).resolve()
    WorkspaceSettingsStore(client.app.state.sessions.data_root).register(canonical)
    return {"workspace_id": workspace_id(canonical)}


def commit_repo(repo):
    for args in (["init"], ["add", "."], ["-c", "user.name=Test", "-c", "user.email=test@example.com", "commit", "--allow-empty", "-m", "initial"]):
        subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True)


@pytest.mark.parametrize("has_tool_batch", [True, False])
def test_steer_endpoint_accepts_one_message_for_the_active_run(monkeypatch, has_tool_batch, sample_workspace):
    running = Event()
    finish = Event()
    histories = []

    def first_tool():
        running.set()
        assert finish.wait(timeout=5)
        return "first result"

    class TestModel:
        def generate(self, messages, *, on_token=None):
            histories.append(messages)
            if len(histories) == 1:
                if has_tool_batch:
                    return Message(role=RoleEnum.ASSISTANT, tool_calls=[
                        ToolCall(id="call-1", name="first"),
                        ToolCall(id="call-2", name="second"),
                    ])
                running.set()
                assert finish.wait(timeout=5)
            return Message(role=RoleEnum.ASSISTANT, content="Finished")

    registry = ToolRegistry()
    registry.register(ToolSpec(name="first", description="First tool", parameters={}, handler=first_tool))
    registry.register(ToolSpec(name="second", description="Second tool", parameters={}, handler=lambda: "second result"))
    model = TestModel()
    monkeypatch.setattr(
        "harness.api.services.session_execution.build_runtime_for_session",
        lambda *args, **kwargs: (AgentRuntime(model=model, registry=registry), model, registry),
    )
    app = create_app()
    with TestClient(app, base_url="http://localhost", client=("127.0.0.1", 12345)) as client, ThreadPoolExecutor(max_workers=3) as pool:
        session_id = client.post("/sessions", json=session_payload(sample_workspace, client)).json()["id"]
        other_id = client.post("/sessions", json=session_payload(sample_workspace, client)).json()["id"]
        path = f"/sessions/{session_id}"
        assert client.put(f"{path}/settings", json={"provider": "deepseek", "model": DEFAULT_MODEL}).status_code == 200
        WorkspaceSettingsStore(app.state.transcripts.data_root).save(sample_workspace, WorkspaceSettings())
        stream = pool.submit(client.post, f"{path}/messages", json={"content": "Start"})
        try:
            assert running.wait(timeout=5)
            events = app.state.sessions.open_transcript(session_id).read_events()
            run_id = next(event.run_id for event in events if event.type == SessionEventType.RUN_STARTED)
            url = f"/steering/sessions/{session_id}/runs/{run_id}"
            payload = {"session_id": session_id, "run_id": run_id, "content": "Use Python"}
            for wrong_session, wrong_run in (
                (session_id, "wrong-run"),
                (other_id, run_id),
            ):
                rejected = client.post(
                    f"/steering/sessions/{wrong_session}/runs/{wrong_run}",
                    json={**payload, "session_id": wrong_session, "run_id": wrong_run},
                )
                assert rejected.status_code == 409
                assert rejected.json()["detail"]["error"] == "run_not_active"
            for field in ("session_id", "run_id"):
                mismatch = client.post(url, json={**payload, field: "wrong-id"})
                assert mismatch.status_code == 422
                assert mismatch.json()["detail"]["error"] == "steer_target_mismatch"
            assert client.post(url, json={"content": "Missing IDs"}).status_code == 422
            assert client.post(url, json={**payload, "content": "   "}).status_code == 422

            first = pool.submit(client.post, url, json=payload)
            second = pool.submit(client.post, url, json=payload)
            accepted, rejected = sorted(
                [first.result(timeout=5), second.result(timeout=5)],
                key=lambda response: response.status_code,
            )
            assert accepted.status_code == 202
            steer_id = accepted.json()["steer_id"]
            assert steer_id
            assert accepted.json() == {"status": "pending", "run_id": run_id, "steer_id": steer_id}
            assert rejected.status_code == 409
            assert rejected.json()["detail"]["error"] == "steer_already_pending"
            assert not stream.done()
            target = f"{url}/{steer_id}"
            assert client.put(target, json={"content": " "}).status_code == 422
            assert client.delete(target).status_code == 204
            replacement = client.post(url, json=payload)
            assert replacement.status_code == 202
            replacement_id = replacement.json()["steer_id"]
            assert replacement_id != steer_id
            for stale in (
                client.put(target, json={"content": "Stale edit"}),
                client.delete(target),
            ):
                assert stale.status_code == 409
                assert stale.json()["detail"]["error"] == "steer_not_pending"
            replacement_target = f"{url}/{replacement_id}"
            updated = client.put(replacement_target, json={"content": "Use Rust"})
            assert updated.status_code == 200
            assert updated.json() == replacement.json()
        finally:
            finish.set()

        response = stream.result(timeout=5)
        assert response.status_code == 200
        assert "event: done" in response.text
        events = app.state.sessions.open_transcript(session_id).read_events()
        done = next(event for event in events if event.type == SessionEventType.DONE)
        if has_tool_batch:
            assert len(histories) == 2
            assert [(message.role, message.content) for message in histories[1]] == [
                (RoleEnum.USER, "Start"),
                (RoleEnum.ASSISTANT, ""),
                (RoleEnum.TOOL, "first result"),
                (RoleEnum.TOOL, "second result"),
                (RoleEnum.USER, "Use Rust"),
            ]
            assert [event.tool_call_id for event in events if event.type == SessionEventType.TOOL_RESULT] == [
                "call-1", "call-2",
            ]
            assert response.text.rindex("event: tool_result") < response.text.index("event: user_message")
            applied = [event for event in events if event.payload.get("source") == "steer"]
            assert [event.payload["steer_id"] for event in applied] == [replacement_id]
            assert "unapplied_steer" not in done.payload
            assert [message["content"] for message in client.get(path).json()["messages"]] == [
                "Start", "", "first result", "second result", "Use Rust", "Finished",
            ]
        else:
            assert len(histories) == 1
            assert done.payload["unapplied_steer"] == "Use Rust"
            assert done.payload["unapplied_steer_id"] == replacement_id
            assert '"unapplied_steer": "Use Rust"' in response.text
        rejected = client.post(url, json={**payload, "content": "Too late"})
        assert rejected.status_code == 409
        assert rejected.json()["detail"]["error"] == "run_not_active"


@pytest.mark.parametrize("decision", ["approve", "deny"])
def test_tool_approval_api_gates_exact_call_and_allows_run_to_continue(
    monkeypatch, sample_workspace, decision,
):
    gated_calls = []
    ungated_calls = []

    class ApprovalModel:
        def generate(self, messages, *, on_token=None):
            if not any(message.role == RoleEnum.TOOL for message in messages):
                return Message(role=RoleEnum.ASSISTANT, tool_calls=[
                    ToolCall(id="gated-call-1", name="gated", arguments={"value": "exact argument"}),
                    ToolCall(id="open-call-1", name="open"),
                ])
            return Message(role=RoleEnum.ASSISTANT, content="Finished")

    registry = ToolRegistry()
    registry.register(ToolSpec(
        name="gated", description="Requires approval",
        parameters={"type": "object", "properties": {"value": {"type": "string"}}, "required": ["value"]},
        handler=lambda value: gated_calls.append(value) or "gated result",
    ))
    registry.register(ToolSpec(
        name="open", description="Does not require approval", parameters={},
        handler=lambda: ungated_calls.append("executed") or "open result",
    ))
    model = ApprovalModel()
    monkeypatch.setattr(
        "harness.api.services.session_execution.build_runtime_for_session",
        # Bound the worker even if polling fails before we learn the approval ID.
        lambda *args, **kwargs: (
            AgentRuntime(model=model, registry=registry, max_run_seconds=10), model, registry,
        ),
    )
    app = create_app()
    with (
        TestClient(app, base_url="http://localhost:8000", client=("127.0.0.1", 12345)) as client,
        ThreadPoolExecutor(max_workers=2) as pool,
    ):
        session = client.post("/sessions", json=session_payload(sample_workspace, client)).json()
        session_id = session["id"]
        other_id = client.post("/sessions", json=session_payload(sample_workspace, client)).json()["id"]
        assert client.put(f"/sessions/{session_id}/settings", json={"provider": "deepseek", "model": DEFAULT_MODEL}).status_code == 200
        WorkspaceSettingsStore(app.state.transcripts.data_root).save(
            session["workspace"],
            WorkspaceSettings(tool_approval=ToolApprovalPolicy(mode="selected", tools=["gated"])),
        )
        stream = pool.submit(client.post, f"/sessions/{session_id}/messages", json={"content": "Run tools"})
        run_id = approval_id = None
        try:
            deadline = monotonic() + 5
            approval_event = None
            while monotonic() < deadline:
                events = app.state.sessions.open_transcript(session_id).read_events()
                approval_event = next(
                    (event for event in events if event.type == SessionEventType.TOOL_APPROVAL_REQUESTED), None,
                )
                if approval_event is not None:
                    break
                sleep(0.02)
            assert approval_event is not None, "run did not announce its pending tool approval"
            data = approval_event.payload
            assert data["session_id"] == session_id
            assert data["tool_call_id"] == "gated-call-1"
            assert data["name"] == "gated"
            assert data["arguments"] == {"value": "exact argument"}
            assert gated_calls == []
            assert ungated_calls == []
            assert not stream.done()
            run_id, approval_id = data["run_id"], data["approval_id"]
            approval_url = f"/sessions/{session_id}/runs/{run_id}/approvals/{approval_id}"

            # A browser from outside the local UI origins cannot decide the request.
            nonlocal_origin = client.post(
                approval_url,
                json={"decision": decision},
                headers={"Origin": "https://attacker.example"},
            )
            assert nonlocal_origin.status_code == 403
            wrong_session = client.post(
                f"/sessions/{other_id}/runs/{run_id}/approvals/{approval_id}", json={"decision": decision},
            )
            wrong_run = client.post(
                f"/sessions/{session_id}/runs/not-this-run/approvals/{approval_id}", json={"decision": decision},
            )
            wrong_approval = client.post(
                f"/sessions/{session_id}/runs/{run_id}/approvals/not-this-approval", json={"decision": decision},
            )
            for rejected in (wrong_session, wrong_run, wrong_approval):
                assert rejected.status_code == 409
                assert rejected.json()["detail"]["error"] == "approval_not_pending"
            assert gated_calls == []
            assert ungated_calls == []
            assert not stream.done()

            accepted = client.post(
                approval_url, json={"decision": decision}, headers={"Origin": "http://localhost:8000"},
            )
            assert accepted.status_code == 204
            duplicate = client.post(approval_url, json={"decision": decision})
            assert duplicate.status_code == 409
            assert duplicate.json()["detail"]["error"] == "approval_not_pending"

            response = stream.result(timeout=5)
            assert response.status_code == 200
            assert response.headers["content-type"].startswith("text/event-stream")
            sse_events = [
                (lines[0].removeprefix("event: "), json.loads(lines[1].removeprefix("data: ")))
                for block in response.text.strip().split("\n\n")
                if (lines := block.splitlines()) and lines[0].startswith("event: ")
            ]
            requested = [payload for name, payload in sse_events if name == "tool_approval_requested"]
            assert requested == [data]
            assert [name for name, _ in sse_events].count("tool_approval_resolved") == 1
            assert sse_events[-1][0] == "done"
            assert sse_events[-1][1]["status"] == "ok"
            assert gated_calls == (["exact argument"] if decision == "approve" else [])
            assert ungated_calls == ["executed"]
            resolved = [
                event for event in app.state.sessions.open_transcript(session_id).read_events()
                if event.type == SessionEventType.TOOL_APPROVAL_RESOLVED
            ]
            assert len(resolved) == 1
            assert resolved[0].payload["approval_id"] == approval_id
            assert resolved[0].payload["decision"] == ("approved" if decision == "approve" else "denied")
            assert [payload for name, payload in sse_events if name == "tool_approval_resolved"] == [
                resolved[0].payload,
            ]
        finally:
            # Never leave the blocking SSE request behind if an assertion fails.
            if not stream.done() and run_id is not None and approval_id is not None:
                app.state.sessions.approvals.submit_decision(session_id, run_id, approval_id, "deny")


def test_stream_disconnect_cancels_pending_approval(monkeypatch, sample_workspace):
    import asyncio

    invoked = Event()

    class Model:
        def generate(self, messages, *, on_token=None):
            if messages[-1].role == RoleEnum.TOOL:
                return Message(role=RoleEnum.ASSISTANT, content="Finished")
            return Message(role=RoleEnum.ASSISTANT, tool_calls=[ToolCall(id="one", name="gated")])

    registry = ToolRegistry()
    registry.register(ToolSpec(name="gated", description="Requires approval", parameters={}, handler=invoked.set))
    model = Model()
    monkeypatch.setattr(
        "harness.api.services.session_execution.build_runtime_for_session",
        lambda *args, **kwargs: (AgentRuntime(model, registry, max_run_seconds=10), model, registry),
    )
    app = create_app()
    with TestClient(app, base_url="http://localhost", client=("127.0.0.1", 12345)) as client:
        session_id = client.post("/sessions", json=session_payload(sample_workspace, client)).json()["id"]
        assert client.post("/workspaces", json={"path": str(sample_workspace)}).status_code == 200
        assert client.put(f"/sessions/{session_id}/settings", json={"provider": "deepseek", "model": DEFAULT_MODEL}).status_code == 200
        path = f"/sessions/{session_id}/messages"
        scope = {
            "type": "http", "asgi": {"version": "3.0", "spec_version": "2.4"},
            "method": "POST", "scheme": "http", "path": path, "root_path": "", "query_string": b"",
            "headers": [(b"content-type", b"application/json")],
            "client": ("127.0.0.1", 12345), "server": ("localhost", 80),
        }

        async def disconnect_at_prompt():
            inbound = asyncio.Queue()
            inbound.put_nowait({"type": "http.request", "body": b'{"content":"Run gated tool"}'})
            prompt = None

            async def send(message):
                nonlocal prompt
                frame = message.get("body", b"")
                if frame.startswith(b"event: tool_approval_requested\n"):
                    prompt = json.loads(frame.splitlines()[1].removeprefix(b"data: "))
                    # A real receive-side disconnect with no later send failure.
                    inbound.put_nowait({"type": "http.disconnect"})

            await asyncio.wait_for(app(scope, inbound.get, send), timeout=3)
            return prompt

        prompt = asyncio.run(disconnect_at_prompt())
        assert prompt is not None
        decision_url = f"/sessions/{session_id}/runs/{prompt['run_id']}/approvals/{prompt['approval_id']}"
        assert client.post(decision_url, json={"decision": "approve"}).status_code == 409
        store = app.state.sessions
        deadline = monotonic() + 3
        while not store.reserve_run(session_id):
            assert monotonic() < deadline, "disconnect left the run reserved"
            sleep(0.02)
        store.release_run(session_id)
        assert not invoked.is_set()
        events = store.open_transcript(session_id).read_events()
        resolution = next(event for event in events if event.type == SessionEventType.TOOL_APPROVAL_RESOLVED)
        assert resolution.payload["decision"] == "cancelled"
        assert any(event.payload.get("error_code") == "approval_cancelled" for event in events)


def test_create_session_reopens_from_only_jsonl(sample_workspace) -> None:
    app = create_app()

    with TestClient(app) as client:
        response = client.post("/sessions", json=session_payload(sample_workspace, client))
        assert response.status_code == 201
        body = response.json()
        assert body["id"]
        assert body["model"] is None
        assert body["provider"] is None
        assert body["workspace"] == str(sample_workspace.resolve())
        assert {"source_repo", "baseline_sha", "context"}.isdisjoint(body)
        assert body["messages"] == []
        assert body["input_tokens"] == 0
        assert body["output_tokens"] == 0
        assert body["total_tokens"] == 0
        files = [path for path in app.state.transcripts.data_root.rglob("*") if path.is_file()]
        assert {path.name for path in files} == {"events.jsonl", "workspace.json", "meta.json", "settings.json"}
        events = next(path for path in files if path.name == "events.jsonl")
        assert (events.parent / "blobs").is_dir()
        (events.parent / "meta.json").unlink()  # Replay depends only on events.

    with TestClient(create_app()) as client:
        fetched = client.get(f"/sessions/{body['id']}")
        assert fetched.status_code == 200
        assert fetched.json() == {**body, "context": None}


def test_session_context_reports_saved_measurement_and_totals(sample_workspace) -> None:
    app = create_app()

    with TestClient(app, base_url="http://localhost", client=("127.0.0.1", 12345)) as client:
        created = client.post("/sessions", json=session_payload(sample_workspace, client)).json()
        url = f"/sessions/{created['id']}/context"
        empty = client.get(url)
        assert empty.status_code == 200
        assert empty.json() == {
            "context_window": None,
            "cumulative_input_tokens": 0,
            "cumulative_output_tokens": 0,
            "model": None,
            "compaction_suggested": None,
        }

        session = app.state.sessions.get(created["id"])
        assert session is not None
        assert client.put(f"/sessions/{created['id']}/settings", json={
            "provider": "openrouter", "model": DEFAULT_MODEL,
        }).status_code == 200
        session.context = ContextSnapshot(
            model=DEFAULT_MODEL,
            context_window=1_000_000,
            input_tokens=1_200,
            output_tokens=50,
            reserved_output=4_096,
            threshold_tokens=1_000_001,
            compaction_required=False,
        )
        session.input_tokens = 5_000
        session.output_tokens = 300
        app.state.sessions.save(session)

        measured = client.get(url)
        assert measured.status_code == 200
        assert measured.json() == {
            "context_window": 1_000_000,
            "cumulative_input_tokens": 5_000,
            "cumulative_output_tokens": 300,
            "model": DEFAULT_MODEL,
            "compaction_suggested": False,
        }

        session.context = session.context.model_copy(update={"compaction_required": True})
        app.state.sessions.save(session)
        assert client.get(url).json()["compaction_suggested"] is True
        assert client.get("/sessions/missing/context").status_code == 404


def test_explicit_session_selections_survive_other_session_creation(sample_workspace):
    with TestClient(create_app(), base_url="http://localhost", client=("127.0.0.1", 12345)) as client:
        payload = session_payload(sample_workspace, client)
        first = client.post("/sessions", json=payload)
        assert first.status_code == 201
        saved = first.json()
        assert (saved["provider"], saved["model"]) == (None, None)
        selected = client.put(f"/sessions/{saved['id']}/settings", json={"provider": "openrouter", "model": "example/model:free"})
        assert selected.status_code == 200
        assert selected.json() == {"provider": "openrouter", "model": "example/model:free"}
        second = client.post("/sessions", json=payload)
        assert second.status_code == 201
        assert (second.json()["provider"], second.json()["model"]) == (None, None)
        assert (client.get(f"/sessions/{saved['id']}").json()["provider"], client.get(f"/sessions/{saved['id']}").json()["model"]) == ("openrouter", "example/model:free")
        assert client.patch(f"/sessions/{saved['id']}", json={"provider": "local", "model": DEFAULT_MODEL}).status_code == 405


def test_current_session_model_switch_updates_that_session(sample_workspace):
    with TestClient(create_app(), base_url="http://localhost", client=("127.0.0.1", 12345)) as client:
        created = client.post("/sessions", json=session_payload(sample_workspace, client)).json()
        assert client.put(f"/sessions/{created['id']}/settings", json={"provider": "deepseek", "model": DEFAULT_MODEL}).status_code == 200
        response = client.put(f"/sessions/{created['id']}/settings", json={"provider": "deepseek", "model": "deepseek-v4-pro"})
        assert response.status_code == 200
        assert response.json() == {"provider": "deepseek", "model": "deepseek-v4-pro"}
        assert client.get(f"/sessions/{created['id']}").json()["model"] == "deepseek-v4-pro"


@pytest.mark.parametrize("missing", ["workspace_id"])
def test_session_creation_requires_explicit_setup(sample_workspace, missing):
    with TestClient(create_app()) as client:
        response = client.post("/sessions", json={})
        assert response.status_code == 422


@pytest.mark.parametrize(("name", "detail"), [
    ("missing", "does not exist"),
    ("file.txt", "must be a directory"),
])
def test_create_session_rejects_invalid_workspace(tmp_path: Path, name, detail) -> None:
    (tmp_path / "file.txt").touch()
    with TestClient(create_app(), base_url="http://localhost", client=("127.0.0.1", 12345)) as client:
        response = client.post("/workspaces", json={"path": str(tmp_path / name)})
        assert response.status_code == 400
        assert detail in response.json()["detail"]


def test_workspace_path_search_limits_matches_and_can_include_folders(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "src").mkdir()
    (repo / ".gitignore").write_text("runtime-ignored.py\n")
    (repo / "src" / "runtime").touch()
    (repo / "src" / "[slug].py").touch()
    commit_repo(repo)

    with TestClient(create_app()) as client:
        response = client.post("/sessions", json=session_payload(repo, client))
        assert response.status_code == 201
        session = response.json()
        workspace = Path(session["workspace"])
        (workspace / "runtime-ignored.py").touch()
        for index in range(12):
            (workspace / f"runtime-{index:02}.py").touch()
        outside = tmp_path / "runtime-outside.py"
        outside.touch()
        (workspace / "runtime-link.py").symlink_to(outside)

        route = f"/sessions/{session['id']}/files/search"
        response = client.get(route, params={"query": "runtime", "limit": 10})
        assert response.status_code == 200
        paths = response.json()
        assert len(paths) == len(set(paths)) == 10
        visible = {"src/runtime", *(f"runtime-{index:02}.py" for index in range(12))}
        assert set(paths) <= visible
        assert set(client.get(route, params={"query": "RUNTIME"}).json()) == visible
        assert "src/runtime" in client.get(route, params={"query": "src"}).json()
        assert "src/" not in client.get(route, params={"query": "src"}).json()
        assert "src/" in client.get(route, params={"query": "src", "include_directories": True}).json()
        assert client.get(route, params={"query": "[slug"}).json()[0] == "src/[slug].py"
        initial = client.get(route, params={"query": "", "limit": 10})
        assert initial.status_code == 200
        assert len(initial.json()) == 10


def test_workspace_path_search_tracks_live_changes_in_separate_workspaces(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "existing.py").touch()
    other = tmp_path / "other"
    other.mkdir()
    with TestClient(create_app()) as client:
        first = client.post("/sessions", json=session_payload(repo, client)).json()
        second = client.post("/sessions", json=session_payload(other, client)).json()
        first_workspace = Path(first["workspace"])
        first_route = f"/sessions/{first['id']}/files/search"
        second_route = f"/sessions/{second['id']}/files/search"
        (first_workspace / "local.py").touch()

        assert client.get(first_route, params={"query": "existing"}).json() == ["existing.py"]
        assert client.get(first_route, params={"query": "local"}).json() == ["local.py"]
        assert client.get(second_route, params={"query": "local"}).json() == []
        (first_workspace / "new-folder").mkdir()
        (first_workspace / "local.py").rename(first_workspace / "new-folder" / "renamed.py")
        assert client.get(first_route, params={"query": "local"}).json() == []

        deadline = monotonic() + 5
        while True:
            result = client.get(first_route, params={"query": "new-folder/renamed"})
            assert result.status_code == 200
            if result.json() == ["new-folder/renamed.py"] or monotonic() >= deadline:
                break
            sleep(0.05)
        assert result.json() == ["new-folder/renamed.py"]
        assert "new-folder/renamed.py" not in client.get(second_route, params={"query": "renamed"}).json()


def test_get_session_not_found() -> None:
    app = create_app()

    with TestClient(app) as client:
        response = client.get("/sessions/does-not-exist")
        assert response.status_code == 404


def test_delete_session_removes_persisted_history_only(tmp_path: Path) -> None:
    from harness.enums import RoleEnum
    from harness.session_events.events import SessionEvent, SessionEventType
    from harness.types import Message

    workspace = tmp_path / "repo"
    workspace.mkdir()
    source = workspace / "main.py"
    source.write_text("print('keep me')\n")
    app = create_app()
    with TestClient(app) as client:
        session = client.post("/sessions", json=session_payload(workspace, client)).json()
        sid = session["id"]
        survivor = client.post("/sessions", json=session_payload(workspace, client)).json()["id"]
        transcript = app.state.transcripts.open_session(workspace_root=session["workspace"], session_id=sid)
        message = Message(role=RoleEnum.USER, content="Private conversation")
        transcript.append(SessionEvent(
            type=SessionEventType.USER_MESSAGE,
            session_id=sid,
            payload={"message_index": 0, "message": message.model_dump(mode="json")},
        ))
        assert client.get(f"/sessions/{sid}").json()["messages"][0]["content"] == message.content
        response = client.delete(f"/sessions/{sid}")
        assert response.status_code == 204
        assert response.content == b""
        assert client.get(f"/sessions/{sid}").status_code == 404
        assert client.get(f"/sessions/{survivor}").status_code == 200
        assert not transcript.path.exists()
        assert not transcript.path.parent.exists()
        assert source.read_text() == "print('keep me')\n"
    # A process restart must not restore the deleted transcript.
    with TestClient(create_app()) as client:
        assert client.get(f"/sessions/{sid}").status_code == 404
        assert client.get(f"/sessions/{survivor}").status_code == 200


def test_delete_missing_session_returns_404(sample_workspace) -> None:
    with TestClient(create_app()) as client:
        assert client.delete("/sessions/missing").status_code == 404
        sid = client.post("/sessions", json=session_payload(sample_workspace, client)).json()["id"]
        assert client.delete(f"/sessions/{sid}").status_code == 204
        assert client.delete(f"/sessions/{sid}").status_code == 404


def test_delete_busy_session_is_rejected_until_run_ends(sample_workspace) -> None:
    app = create_app()
    with TestClient(app) as client:
        sid = client.post("/sessions", json=session_payload(sample_workspace, client)).json()["id"]
        assert app.state.sessions.reserve_run(sid)
        response = client.delete(f"/sessions/{sid}")
        assert response.status_code == 409
        assert response.json()["detail"] == {"error": "run_in_progress"}
        assert client.get(f"/sessions/{sid}").status_code == 200
        app.state.sessions.release_run(sid)
        assert client.delete(f"/sessions/{sid}").status_code == 204


def test_delete_before_run_claim_cannot_resurrect_session(monkeypatch, sample_workspace) -> None:
    app = create_app()
    with TestClient(app) as client:
        sid = client.post("/sessions", json=session_payload(sample_workspace, client)).json()["id"]
        store = app.state.sessions
        original_reserve_run = store.reserve_run

        def delete_before_claim(session_id):
            assert store.delete(session_id)
            return original_reserve_run(session_id)

        monkeypatch.setattr(store, "reserve_run", delete_before_claim)
        response = client.post(f"/sessions/{sid}/messages", json={"content": "go"})
        assert response.status_code == 404
        assert store.get(sid) is None
        assert sid not in store._busy


def test_session_transcripts_use_selected_workspace_and_delete_with_session(tmp_path):
    from harness.session_events import workspace_id
    from harness.session_events.transcript import Transcript

    repo = tmp_path / "repo"
    repo.mkdir()
    app = create_app()
    with TestClient(app) as client:
        body = session_payload(repo, client)
        first = client.post("/sessions", json=body).json()
        second = client.post("/sessions", json=body).json()
        directory = app.state.transcripts.data_root / "workspaces" / workspace_id(repo) / "sessions"
        path = directory / first["id"] / "events.jsonl"
        events = Transcript(path).read_events()
        assert len(events) == 1
        assert events[0].type == "session_started"
        assert events[0].payload["session_id"] == first["id"]
        assert events[0].payload["workspace"] == first["workspace"]
        assert not path.is_relative_to(repo)
        second_path = directory / second["id"] / "events.jsonl"
        assert second_path.exists()
        assert app.state.sessions.reserve_run(first["id"])
        assert client.delete(f"/sessions/{first['id']}").status_code == 409
        assert path.exists()
        app.state.sessions.release_run(first["id"])
        assert client.delete(f"/sessions/{first['id']}").status_code == 204
        assert not path.exists()
        assert second_path.exists()


def test_transcript_write_failure_does_not_create_session_or_change_workspace(tmp_path, monkeypatch):
    from harness.session_events.transcript import Transcript

    repo = tmp_path / "repo"
    repo.mkdir()
    source = repo / "keep.txt"
    source.write_text("keep me")

    def fail(*args, **kwargs):
        raise OSError("disk full")
    monkeypatch.setattr(Transcript, "append", fail)
    app = create_app()
    with TestClient(app, raise_server_exceptions=False) as client:
        response = client.post("/sessions", json=session_payload(repo, client))
        assert response.status_code == 500
        assert not list(app.state.transcripts.data_root.rglob("events.jsonl"))
        assert source.read_text() == "keep me"
