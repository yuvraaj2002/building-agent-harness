from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import subprocess
from threading import Event
from time import monotonic, sleep

from fastapi.testclient import TestClient

from harness.api.app import create_app
from harness.providers import DEFAULT_MODEL
from harness.session_events.events import SessionEventType
from harness.types.context import ContextSnapshot


def commit_repo(repo):
    for args in (["init"], ["add", "."], ["-c", "user.name=Test", "-c", "user.email=test@example.com", "commit", "--allow-empty", "-m", "initial"]):
        subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True)
    return subprocess.check_output(["git", "-C", str(repo), "rev-parse", "HEAD"]).decode().strip()


def test_steer_endpoint_accepts_one_message_for_the_active_run(monkeypatch):
    running = Event()
    finish = Event()

    class BlockingRuntime:
        last_run_usage = None

        def advance(self, session, *, on_event):
            running.set()
            assert finish.wait(timeout=5)

        def is_idle(self):
            return True

        def wait_for_idle(self):
            pass

    monkeypatch.setattr(
        "harness.api.routes.sessions.build_runtime_for_session",
        lambda *args, **kwargs: (BlockingRuntime(), None, None),
    )
    app = create_app()
    with TestClient(app) as client, ThreadPoolExecutor(max_workers=3) as pool:
        session_id = client.post("/sessions", json={}).json()["id"]
        other_id = client.post("/sessions", json={}).json()["id"]
        path = f"/sessions/{session_id}"
        stream = pool.submit(client.post, f"{path}/messages", json={"content": "Start"})
        try:
            assert running.wait(timeout=5)
            events = app.state.sessions.open_transcript(session_id).read_events()
            run_id = next(event.run_id for event in events if event.type == SessionEventType.RUN_STARTED)
            url = f"{path}/runs/{run_id}/steer"
            payload = {"session_id": session_id, "run_id": run_id, "content": "Use Python"}
            for wrong_session, wrong_run in (
                (session_id, "wrong-run"),
                (other_id, run_id),
            ):
                rejected = client.post(
                    f"/sessions/{wrong_session}/runs/{wrong_run}/steer",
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
            second = pool.submit(client.post, url, json={**payload, "content": "Use TypeScript"})
            accepted, rejected = sorted(
                [first.result(timeout=5), second.result(timeout=5)],
                key=lambda response: response.status_code,
            )
            assert accepted.status_code == 202
            assert accepted.json() == {"status": "pending", "run_id": run_id}
            assert rejected.status_code == 409
            assert rejected.json()["detail"]["error"] == "steer_already_pending"
            assert not stream.done()
        finally:
            finish.set()

        response = stream.result(timeout=5)
        assert response.status_code == 200
        assert "event: done" in response.text
        rejected = client.post(url, json={**payload, "content": "Too late"})
        assert rejected.status_code == 409
        assert rejected.json()["detail"]["error"] == "run_not_active"


def test_create_session_reopens_from_only_jsonl() -> None:
    app = create_app()

    with TestClient(app) as client:
        response = client.post("/sessions", json={"model": DEFAULT_MODEL})
        assert response.status_code == 201
        body = response.json()
        assert body["id"]
        assert body["model"] == DEFAULT_MODEL
        assert body["provider"] == "deepseek"
        assert body["messages"] == []
        assert body["input_tokens"] == 0
        assert body["output_tokens"] == 0
        assert body["total_tokens"] == 0
        files = [path for path in app.state.transcripts.data_root.rglob("*") if path.is_file()]
        assert len(files) == 1 and files[0].name == "transcript.jsonl"

    with TestClient(create_app()) as client:
        fetched = client.get(f"/sessions/{body['id']}")
        assert fetched.status_code == 200
        assert fetched.json() == body


def test_session_context_reports_saved_measurement_and_totals() -> None:
    app = create_app()

    with TestClient(app) as client:
        created = client.post("/sessions", json={"model": DEFAULT_MODEL}).json()
        url = f"/sessions/{created['id']}/context"
        empty = client.get(url)
        assert empty.status_code == 200
        assert empty.json() == {
            "context_window": None,
            "cumulative_input_tokens": 0,
            "cumulative_output_tokens": 0,
            "model": DEFAULT_MODEL,
            "compaction_suggested": None,
        }

        session = app.state.sessions.get(created["id"])
        assert session is not None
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


def test_new_session_defaults_allow_override_and_leave_saved_selections_intact(tmp_path, monkeypatch):
    env_file = tmp_path / ".env"
    env_file.write_text("HARNESS_PROVIDER=openrouter\nHARNESS_MODEL=example/model:free\n")
    with TestClient(create_app()) as client:
        first = client.post("/sessions", json={})
        assert first.status_code == 201
        saved = first.json()
        assert (saved["provider"], saved["model"]) == ("openrouter", "example/model:free")

        monkeypatch.setenv("HARNESS_PROVIDER", "deepseek")
        monkeypatch.setenv("HARNESS_MODEL", "deepseek-flash")
        second = client.post("/sessions", json={}).json()
        assert (second["provider"], second["model"]) == ("deepseek", "deepseek-flash")
        assert client.get(f"/sessions/{saved['id']}").json() == saved

        unsupported = client.post("/sessions", json={"provider": "local", "model": DEFAULT_MODEL})
        assert unsupported.status_code == 422


def test_default_cloud_provider_supplies_model_id(tmp_path):
    (tmp_path / ".env").write_text("HARNESS_PROVIDER=deepseek\n")
    with TestClient(create_app()) as client:
        response = client.post("/sessions", json={})
        assert response.status_code == 201
        assert response.json()["provider"] == "deepseek"
        assert response.json()["model"] == DEFAULT_MODEL


def test_create_session_with_repo(tmp_path: Path) -> None:
    repo = tmp_path / "workspace"
    repo.mkdir()
    sha = commit_repo(repo)
    app = create_app()

    with TestClient(app) as client:
        response = client.post(
            "/sessions",
            json={"repo": str(repo), "baseline_sha": sha, "provider": "deepseek", "model": DEFAULT_MODEL},
        )
        assert response.status_code == 201
        body = response.json()
        assert body["workspace"] != str(repo.resolve())
        assert Path(body["workspace"]).is_dir()
        assert body["source_repo"] == str(repo.resolve())
        assert body["baseline_sha"] == sha
        assert body["model"] == DEFAULT_MODEL


def test_create_session_rejects_bad_repo(tmp_path: Path) -> None:
    app = create_app()

    with TestClient(app) as client:
        response = client.post(
            "/sessions",
            json={"repo": str(tmp_path / "missing"), "baseline_sha": "0" * 40},
        )
        assert response.status_code == 400
        assert "does not exist" in response.json()["detail"]


def test_workspace_path_search_limits_matches_and_can_include_folders(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "src").mkdir()
    (repo / ".gitignore").write_text("runtime-ignored.py\n")
    (repo / "src" / "runtime").touch()
    (repo / "src" / "[slug].py").touch()
    sha = commit_repo(repo)

    with TestClient(create_app()) as client:
        response = client.post("/sessions", json={"repo": str(repo), "baseline_sha": sha})
        assert response.status_code == 201
        session = response.json()
        workspace = Path(session["workspace"])
        (repo / "runtime-source-only.py").touch()
        (workspace / "runtime-ignored.py").touch()
        for index in range(12):
            (workspace / f"runtime-{index:02}.py").touch()
        outside = repo / "runtime-outside.py"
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


def test_workspace_path_search_tracks_live_changes_in_each_worktree(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "existing.py").touch()
    sha = commit_repo(repo)
    with TestClient(create_app()) as client:
        first = client.post("/sessions", json={"repo": str(repo), "baseline_sha": sha}).json()
        second = client.post("/sessions", json={"repo": str(repo), "baseline_sha": sha}).json()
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
    sha = commit_repo(workspace)
    app = create_app()
    with TestClient(app) as client:
        session = client.post("/sessions", json={"repo": str(workspace), "baseline_sha": sha}).json()
        sid = session["id"]
        survivor = client.post("/sessions", json={}).json()["id"]
        transcript = app.state.transcripts.open_session(workspace_root=session["source_repo"], session_id=sid)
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
        assert source.read_text() == "print('keep me')\n"
    # A process restart must not restore the deleted transcript.
    with TestClient(create_app()) as client:
        assert client.get(f"/sessions/{sid}").status_code == 404
        assert client.get(f"/sessions/{survivor}").status_code == 200


def test_delete_missing_session_returns_404() -> None:
    with TestClient(create_app()) as client:
        assert client.delete("/sessions/missing").status_code == 404
        sid = client.post("/sessions", json={}).json()["id"]
        assert client.delete(f"/sessions/{sid}").status_code == 204
        assert client.delete(f"/sessions/{sid}").status_code == 404


def test_delete_busy_session_is_rejected_until_run_ends() -> None:
    app = create_app()
    with TestClient(app) as client:
        sid = client.post("/sessions", json={}).json()["id"]
        assert app.state.sessions.begin_run(sid)
        response = client.delete(f"/sessions/{sid}")
        assert response.status_code == 409
        assert response.json()["detail"] == {"error": "run_in_progress"}
        assert client.get(f"/sessions/{sid}").status_code == 200
        app.state.sessions.end_run(sid)
        assert client.delete(f"/sessions/{sid}").status_code == 204


def test_delete_before_run_claim_cannot_resurrect_session(monkeypatch) -> None:
    app = create_app()
    with TestClient(app) as client:
        sid = client.post("/sessions", json={}).json()["id"]
        store = app.state.sessions
        original_begin_run = store.begin_run

        def delete_before_claim(session_id):
            assert store.delete(session_id)
            return original_begin_run(session_id)

        monkeypatch.setattr(store, "begin_run", delete_before_claim)
        response = client.post(f"/sessions/{sid}/messages", json={"content": "go"})
        assert response.status_code == 404
        assert store.get(sid) is None
        assert sid not in store._busy


def test_session_transcripts_use_original_repo_and_delete_with_session(tmp_path):
    from harness.session_events import workspace_id
    from harness.session_events.transcript import Transcript

    repo = tmp_path / "repo"
    repo.mkdir()
    sha = commit_repo(repo)
    app = create_app()
    with TestClient(app) as client:
        body = {"repo": str(repo), "baseline_sha": sha}
        first = client.post("/sessions", json=body).json()
        second = client.post("/sessions", json=body).json()
        directory = app.state.transcripts.data_root / "workspaces" / workspace_id(repo) / "sessions"
        path = directory / first["id"] / "transcript.jsonl"
        events = Transcript(path).read_events()
        assert len(events) == 1
        assert events[0].type == "session_started"
        assert events[0].payload["session_id"] == first["id"]
        assert events[0].payload["source_repo"] == str(repo.resolve())
        assert events[0].payload["workspace"] == first["workspace"]
        assert events[0].payload["baseline_sha"] == sha
        assert not path.is_relative_to(repo)
        second_path = directory / second["id"] / "transcript.jsonl"
        assert second_path.exists()
        assert app.state.sessions.begin_run(first["id"])
        assert client.delete(f"/sessions/{first['id']}").status_code == 409
        assert path.exists()
        app.state.sessions.end_run(first["id"])
        assert client.delete(f"/sessions/{first['id']}").status_code == 204
        assert not path.exists()
        assert second_path.exists()


def test_unbound_session_has_start_event():
    from harness.session_events.transcript import Transcript

    app = create_app()
    with TestClient(app) as client:
        response = client.post("/sessions", json={})
        assert response.status_code == 201
        sid = response.json()["id"]
        path = app.state.transcripts.data_root / "unbound" / "sessions" / sid / "transcript.jsonl"
        assert Transcript(path).read_events()[0].payload["source_repo"] is None


def test_transcript_write_failure_does_not_create_session_or_leave_worktree(tmp_path, monkeypatch):
    from harness.session_events.transcript import Transcript

    repo = tmp_path / "repo"
    repo.mkdir()
    sha = commit_repo(repo)
    def fail(*args, **kwargs):
        raise OSError("disk full")
    monkeypatch.setattr(Transcript, "append", fail)
    app = create_app()
    with TestClient(app, raise_server_exceptions=False) as client:
        response = client.post("/sessions", json={"repo": str(repo), "baseline_sha": sha})
        assert response.status_code == 500
        assert not list(app.state.transcripts.data_root.rglob("transcript.jsonl"))
        assert not list((app.state.transcripts.data_root / "worktrees").iterdir())
