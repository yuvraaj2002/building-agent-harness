import subprocess

import pytest
from fastapi import HTTPException

from harness.api.services.workspace_diff import MAX_DIFF_BYTES, WorkspaceDiffService
from harness.api.store import SessionRepository
from harness.session_events.transcript import TranscriptStore


def git(root, *args):
    subprocess.run(["git", "-C", str(root), *args], check=True, capture_output=True)


@pytest.fixture
def workspace(tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    git(root, "init")
    git(root, "config", "user.name", "Test")
    git(root, "config", "user.email", "test@example.com")
    (root / "file.txt").write_text("original\n")
    git(root, "add", ".")
    git(root, "commit", "-m", "initial")
    store = SessionRepository(TranscriptStore(tmp_path / "data"))
    session = store.create(workspace=str(root))
    return root, store, session.id


def test_diff_includes_staged_and_unstaged_and_deleted(workspace):
    root, store, sid = workspace
    (root / "file.txt").write_text("staged\n")
    git(root, "add", "file.txt")
    (root / "file.txt").write_text("working\n")
    result = WorkspaceDiffService().get(sid, store, "file.txt")
    assert result["kind"] == "text"
    assert "-original\n" in result["diff"]
    assert "+working\n" in result["diff"]
    (root / "file.txt").unlink()
    result = WorkspaceDiffService().get(sid, store, "file.txt")
    assert "deleted file mode" in result["diff"]


def test_untracked_binary_and_ignored_files(workspace):
    root, store, sid = workspace
    (root / "new.txt").write_text("new\n")
    (root / "image.png").write_bytes(b"\x89PNG\x00data")
    (root / ".gitignore").write_text("ignored.txt\n")
    (root / "ignored.txt").write_text("secret")
    assert "+new\n" in WorkspaceDiffService().get(sid, store, "new.txt")["diff"]
    assert WorkspaceDiffService().get(sid, store, "image.png")["kind"] == "binary"
    assert WorkspaceDiffService().get(sid, store, "ignored.txt")["diff"] == ""


def test_diff_rejects_paths_outside_workspace(workspace):
    root, store, sid = workspace
    outside = root.parent / "outside.txt"
    outside.write_text("secret")
    (root / "link").symlink_to(outside)
    for path in ("../outside.txt", str(outside), "link", "."):
        with pytest.raises(HTTPException) as error:
            WorkspaceDiffService().get(sid, store, path)
        assert error.value.status_code == 422


def test_unborn_and_non_git(tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    store = SessionRepository(TranscriptStore(tmp_path / "data"))
    sid = store.create(workspace=str(root)).id
    (root / "new.txt").write_text("new\n")
    result = WorkspaceDiffService().get(sid, store, "new.txt")
    assert not result["is_git_repo"] and result["kind"] == "unavailable"
    git(root, "init")
    git(root, "add", "new.txt")
    assert "+new\n" in WorkspaceDiffService().get(sid, store, "new.txt")["diff"]


def test_diff_is_bounded(workspace):
    root, store, sid = workspace
    (root / "new.txt").write_text("x" * (MAX_DIFF_BYTES * 2))
    result = WorkspaceDiffService().get(sid, store, "new.txt")
    assert result["truncated"]
    assert len(result["diff"].encode()) <= MAX_DIFF_BYTES


def test_nested_workspace_and_deleted_tracked_file(workspace):
    root, store, _ = workspace
    nested = root / "sub"
    nested.mkdir()
    (nested / "inside.txt").write_text("before\n")
    git(root, "add", ".")
    git(root, "commit", "-m", "nested")
    sid = store.create(workspace=str(nested)).id
    (nested / "inside.txt").unlink()
    result = WorkspaceDiffService().get(sid, store, "inside.txt")
    assert "deleted file mode" in result["diff"]
    assert "-before\n" in result["diff"]
    with pytest.raises(HTTPException) as error:
        WorkspaceDiffService().get(sid, store, ".")
    assert error.value.status_code == 422


def test_non_utf8_tracked_diff_is_binary(workspace):
    root, store, sid = workspace
    (root / "file.txt").write_bytes(b"bad\xfftext\n")
    assert WorkspaceDiffService().get(sid, store, "file.txt")["kind"] == "binary"


def test_unborn_staged_file_uses_working_tree(tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    git(root, "init")
    (root / "new.txt").write_text("staged\n")
    git(root, "add", "new.txt")
    (root / "new.txt").write_text("working\n")
    store = SessionRepository(TranscriptStore(tmp_path / "data"))
    sid = store.create(workspace=str(root)).id
    result = WorkspaceDiffService().get(sid, store, "new.txt")
    assert "+working\n" in result["diff"]
    assert "+staged\n" not in result["diff"]
