from pathlib import Path
import subprocess

from fastapi.testclient import TestClient

from harness.api.app import create_app


def commit_repo(repo):
    for args in (["init"], ["add", "."], ["-c", "user.name=Test", "-c", "user.email=test@example.com", "commit", "--allow-empty", "-m", "initial"]):
        subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True)
    return subprocess.check_output(["git", "-C", str(repo), "rev-parse", "HEAD"]).decode().strip()


def test_create_session_persists_in_sqlite(tmp_path: Path, monkeypatch) -> None:
    db_path = tmp_path / "sessions.db"
    monkeypatch.setenv("HARNESS_DB_PATH", str(db_path))
    app = create_app()

    with TestClient(app) as client:
        response = client.post("/sessions", json={"model": "qwen3:4b"})
        assert response.status_code == 201
        body = response.json()
        assert body["id"]
        assert body["model"] == "qwen3:4b"
        assert body["messages"] == []
        assert body["input_tokens"] == 0
        assert body["output_tokens"] == 0
        assert body["total_tokens"] == 0
        assert db_path.is_file()

        fetched = client.get(f"/sessions/{body['id']}")
        assert fetched.status_code == 200
        assert fetched.json()["id"] == body["id"]
        assert fetched.json()["model"] == "qwen3:4b"


def test_create_session_with_repo(tmp_path: Path, monkeypatch) -> None:
    db_path = tmp_path / "sessions.db"
    repo = tmp_path / "workspace"
    repo.mkdir()
    sha = commit_repo(repo)
    monkeypatch.setenv("HARNESS_DB_PATH", str(db_path))
    app = create_app()

    with TestClient(app) as client:
        response = client.post(
            "/sessions",
            json={"repo": str(repo), "baseline_sha": sha, "model": "qwen3:4b"},
        )
        assert response.status_code == 201
        body = response.json()
        assert body["workspace"] != str(repo.resolve())
        assert Path(body["workspace"]).is_dir()
        assert body["source_repo"] == str(repo.resolve())
        assert body["baseline_sha"] == sha
        assert body["model"] == "qwen3:4b"


def test_create_session_rejects_bad_repo(tmp_path: Path, monkeypatch) -> None:
    db_path = tmp_path / "sessions.db"
    monkeypatch.setenv("HARNESS_DB_PATH", str(db_path))
    app = create_app()

    with TestClient(app) as client:
        response = client.post(
            "/sessions",
            json={"repo": str(tmp_path / "missing"), "baseline_sha": "0" * 40},
        )
        assert response.status_code == 400
        assert "does not exist" in response.json()["detail"]


def test_get_session_not_found(tmp_path: Path, monkeypatch) -> None:
    db_path = tmp_path / "sessions.db"
    monkeypatch.setenv("HARNESS_DB_PATH", str(db_path))
    app = create_app()

    with TestClient(app) as client:
        response = client.get("/sessions/does-not-exist")
        assert response.status_code == 404


def test_delete_session_removes_persisted_history_only(tmp_path: Path, monkeypatch) -> None:
    from harness.enums import RoleEnum
    from harness.types import Message

    monkeypatch.setenv("HARNESS_DB_PATH", str(tmp_path / "delete.db"))
    workspace = tmp_path / "repo"
    workspace.mkdir()
    source = workspace / "main.py"
    source.write_text("print('keep me')\n")
    sha = commit_repo(workspace)
    app = create_app()
    with TestClient(app) as client:
        sid = client.post("/sessions", json={"repo": str(workspace), "baseline_sha": sha}).json()["id"]
        survivor = client.post("/sessions", json={}).json()["id"]
        session = app.state.sessions.get(sid)
        session.append_message(Message(role=RoleEnum.USER, content="Private conversation"))
        app.state.sessions.save(session)
        response = client.delete(f"/sessions/{sid}")
        assert response.status_code == 204
        assert response.content == b""
        assert client.get(f"/sessions/{sid}").status_code == 404
        assert client.get(f"/sessions/{survivor}").status_code == 200
        assert source.read_text() == "print('keep me')\n"
    # A process restart must not restore the deleted transcript.
    with TestClient(create_app()) as client:
        assert client.get(f"/sessions/{sid}").status_code == 404
        assert client.get(f"/sessions/{survivor}").status_code == 200


def test_delete_missing_session_returns_404(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("HARNESS_DB_PATH", str(tmp_path / "missing.db"))
    with TestClient(create_app()) as client:
        assert client.delete("/sessions/missing").status_code == 404
        sid = client.post("/sessions", json={}).json()["id"]
        assert client.delete(f"/sessions/{sid}").status_code == 204
        assert client.delete(f"/sessions/{sid}").status_code == 404


def test_delete_busy_session_is_rejected_until_run_ends(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("HARNESS_DB_PATH", str(tmp_path / "busy-delete.db"))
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


def test_delete_between_fetch_and_run_claim_cannot_resurrect_session(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("HARNESS_DB_PATH", str(tmp_path / "race.db"))
    app = create_app()
    with TestClient(app) as client:
        sid = client.post("/sessions", json={}).json()["id"]
        store = app.state.sessions
        original_get = store.get

        def delete_after_fetch(session_id):
            session = original_get(session_id)
            assert store.delete(session_id)
            return session

        monkeypatch.setattr(store, "get", delete_after_fetch)
        response = client.post(f"/sessions/{sid}/messages", json={"content": "go"})
        assert response.status_code == 404
        assert original_get(sid) is None
        assert sid not in store._busy


def test_session_transcripts_use_original_repo_and_delete_with_session(tmp_path, monkeypatch):
    from harness.session_events import workspace_id
    from harness.session_events.transcript import Transcript

    repo = tmp_path / "repo"
    repo.mkdir()
    sha = commit_repo(repo)
    monkeypatch.setenv("HARNESS_DB_PATH", str(tmp_path / "sessions.db"))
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


def test_unbound_session_has_start_event(tmp_path, monkeypatch):
    from harness.session_events.transcript import Transcript

    monkeypatch.setenv("HARNESS_DB_PATH", str(tmp_path / "sessions.db"))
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
    monkeypatch.setenv("HARNESS_DB_PATH", str(tmp_path / "sessions.db"))
    def fail(*args, **kwargs):
        raise OSError("disk full")
    monkeypatch.setattr(Transcript, "append", fail)
    app = create_app()
    with TestClient(app, raise_server_exceptions=False) as client:
        response = client.post("/sessions", json={"repo": str(repo), "baseline_sha": sha})
        assert response.status_code == 500
        assert app.state.sessions._conn.execute("SELECT COUNT(*) FROM sessions").fetchone()[0] == 0
        assert not list(app.state.transcripts.data_root.rglob("transcript.jsonl"))
        assert not list((tmp_path / "workspaces").iterdir())
