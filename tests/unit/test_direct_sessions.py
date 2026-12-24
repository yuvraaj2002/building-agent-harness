import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from harness.api.app import create_app
from harness.api.runtime_factory import build_runtime_for_session
from harness.providers import DEFAULT_MODEL
from harness.types import ToolCall
from harness.settings.workspace import WorkspaceSettingsStore


def session_payload(client, workspace):
    workspace_id, _ = WorkspaceSettingsStore(client.app.state.sessions.data_root).register(workspace)
    return {"workspace_id": workspace_id}


def git(workspace, *args):
    return subprocess.run(
        ["git", "-C", str(workspace), *args], check=True, capture_output=True, text=True,
    ).stdout.strip()


@pytest.mark.parametrize("has_git", [False, True])
def test_direct_session_reads_and_edits_live_workspace(tmp_path, has_git):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    source = workspace / "code.py"
    source.write_text("committed\n")
    if has_git:
        git(workspace, "init")
        git(workspace, "add", "code.py")
        git(workspace, "-c", "user.name=Test", "-c", "user.email=test@example.com", "commit", "-m", "initial")
        worktrees = git(workspace, "worktree", "list", "--porcelain")
    source.write_text("local change\n")

    app = create_app()
    with TestClient(app, base_url="http://127.0.0.1", client=("127.0.0.1", 12345)) as client:
        response = client.post("/sessions", json=session_payload(client, workspace))
        assert response.status_code == 201
        body = response.json()
        assert body["workspace"] == str(workspace.resolve())
        if has_git:
            assert git(workspace, "worktree", "list", "--porcelain") == worktrees

        assert client.put(f"/sessions/{body['id']}/settings", json={"provider": "deepseek", "model": DEFAULT_MODEL}).status_code == 200
        session = app.state.sessions.get(body["id"])
        runtime, resources, registry = build_runtime_for_session(session)
        try:
            names = {spec.name for spec in registry.specs()}
            assert ("git_status" in names) == has_git
            assert "run_check" not in names
            result = registry.execute(ToolCall(
                id="read", name="read_files", arguments={"files": [{"path": "code.py"}]},
            ))
            assert result.error is None, result
            assert result.result["files"][0]["content"] == "local change\n"

            patch = "--- a/code.py\n+++ b/code.py\n@@ -1 +1 @@\n-local change\n+updated\n"
            result = registry.execute(ToolCall(id="edit", name="apply_patch", arguments={"patch": patch}))
            assert result.error is None, result
            assert source.read_text() == "updated\n"
        finally:
            resources.close()

        assert client.delete(f"/sessions/{session.id}").status_code == 204
        assert source.read_text() == "updated\n"


def test_workspace_files_lists_recursive_files_from_workspace_root(tmp_path):
    workspace = tmp_path / "workspace"
    (workspace / "src").mkdir(parents=True)
    (workspace / "README.md").write_text("readme")
    (workspace / "src" / "main.py").write_text("main")
    (workspace / "src" / "util.py").write_text("util")

    with TestClient(create_app()) as client:
        response = client.post("/sessions", json=session_payload(client, workspace))
        session_id = response.json()["id"]
        page = client.get(f"/sessions/{session_id}/files", params={"offset": 0}).json()

    assert page == {
        "entries": ["README.md", "src/main.py", "src/util.py"],
        "next_offset": None,
    }

    with TestClient(create_app()) as client:
        response = client.post("/sessions", json=session_payload(client, workspace))
        session_id = response.json()["id"]
        scoped = client.get(f"/sessions/{session_id}/files", params={"path": "src"}).json()

    assert scoped == {"entries": ["src/main.py", "src/util.py"], "next_offset": None}


def test_session_response_omits_managed_worktree_metadata(sample_workspace):
    with TestClient(create_app()) as client:
        response = client.post("/sessions", json=session_payload(client, sample_workspace))
        assert response.status_code == 201
        assert {"source_repo", "baseline_sha"}.isdisjoint(response.json())


def test_replays_legacy_session_start(tmp_path):
    from harness.api.store import SessionRepository
    from harness.session_events.events import SessionEvent, SessionEventType
    from harness.session_events.transcript import TranscriptStore

    workspace = tmp_path / "original"
    workspace.mkdir()
    transcripts = TranscriptStore(tmp_path / "data")
    transcript = transcripts.open_session(workspace_root=workspace, session_id="old")
    transcript.append(SessionEvent(
        type=SessionEventType.SESSION_STARTED,
        payload={"session_id": "old", "workspace": str(workspace)},
    ))

    restored = SessionRepository(transcripts).get("old")
    assert restored.workspace == str(workspace)


@pytest.fixture
def image_workspace(tmp_path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    with TestClient(create_app()) as client:
        yield workspace, client


def _image_session(client, workspace):
    created = client.post("/sessions", json=session_payload(client, workspace))
    assert created.status_code == 201
    return created.json()["id"], Path(created.json()["workspace"])


@pytest.mark.parametrize(("name", "media_type"), [
    ("photo.png", "image/png"),
    ("photo.jpg", "image/jpeg"),
    ("photo.jpeg", "image/jpeg"),
    ("animation.gif", "image/gif"),
    ("photo.webp", "image/webp"),
    ("photo.avif", "image/avif"),
    ("photo.bmp", "image/bmp"),
    ("icon.ico", "image/x-icon"),
    ("vector.SVG", "image/svg+xml"),
])
def test_image_preview_serves_inline_image_bytes(image_workspace, name, media_type):
    workspace, client = image_workspace
    session_id, workspace = _image_session(client, workspace)
    payload = b"\x89PNG\r\n\x1a\nimage-fixture-bytes"
    (workspace / name).write_bytes(payload)

    response = client.get(f"/sessions/{session_id}/files/image", params={"path": name})

    assert response.status_code == 200
    assert response.content == payload
    assert response.headers["content-type"] == media_type
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["content-security-policy"] == "sandbox"
    assert response.headers["x-content-type-options"] == "nosniff"


@pytest.mark.parametrize("name", ["notes.txt", "document.pdf", "README", "photo.heic"])
def test_image_preview_rejects_other_file_types(image_workspace, name):
    workspace, client = image_workspace
    session_id, workspace = _image_session(client, workspace)
    (workspace / name).write_bytes(b"not-an-image")

    response = client.get(f"/sessions/{session_id}/files/image", params={"path": name})

    assert response.status_code == 415


def test_image_preview_reports_missing_and_non_files(image_workspace):
    workspace, client = image_workspace
    session_id, workspace = _image_session(client, workspace)
    (workspace / "folder.png").mkdir()
    url = f"/sessions/{session_id}/files/image"

    assert client.get(url, params={"path": "missing.png"}).status_code == 404
    assert client.get(url, params={"path": "folder.png"}).status_code == 422


def test_image_preview_rejects_paths_outside_workspace(image_workspace, tmp_path):
    workspace, client = image_workspace
    session_id, workspace = _image_session(client, workspace)
    outside = tmp_path / "outside.png"
    outside.write_bytes(b"outside")
    (workspace / "escape.png").symlink_to(outside)
    url = f"/sessions/{session_id}/files/image"

    for path in ("../outside.png", str(outside), "escape.png"):
        assert client.get(url, params={"path": path}).status_code == 422


def test_image_preview_enforces_size_limit(image_workspace, monkeypatch):
    from harness.api.services import files

    workspace, client = image_workspace
    session_id, workspace = _image_session(client, workspace)
    (workspace / "large.png").write_bytes(b"x" * 9)
    monkeypatch.setattr(files, "MAX_IMAGE_PREVIEW_BYTES", 8)

    response = client.get(f"/sessions/{session_id}/files/image", params={"path": "large.png"})

    assert response.status_code == 413
