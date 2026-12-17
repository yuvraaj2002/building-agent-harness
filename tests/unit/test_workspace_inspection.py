import subprocess

import pytest
from fastapi import HTTPException

from harness.workspaces.inspection import WorkspaceInspector


def git(repo, *args):
    return subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True)


def test_plain_folder(tmp_path):
    result = WorkspaceInspector(tmp_path).inspect()
    assert result.path == str(tmp_path.resolve())
    assert result.git_available
    assert not result.is_git_repo
    assert result.branch is None


def test_git_repository_and_nested_folder(tmp_path):
    git(tmp_path, "init")
    git(tmp_path, "symbolic-ref", "HEAD", "refs/heads/example")
    nested = tmp_path / "nested"
    nested.mkdir()
    result = WorkspaceInspector(nested).inspect()
    assert result.path == str(nested.resolve())
    assert result.is_git_repo  # An initial commit is not required.
    assert result.branch == "example"


def test_invalid_paths(tmp_path):
    file = tmp_path / "file"
    file.touch()
    for path in (tmp_path / "missing", file):
        with pytest.raises(HTTPException) as error:
            WorkspaceInspector(path)
        assert error.value.status_code == 400


def test_detached_head_has_no_branch(tmp_path):
    git(tmp_path, "init")
    git(tmp_path, "-c", "user.name=Test", "-c", "user.email=test@example.com", "commit", "--allow-empty", "-m", "initial")
    git(tmp_path, "checkout", "--detach", "HEAD")
    result = WorkspaceInspector(tmp_path).inspect()
    assert result.is_git_repo
    assert result.branch is None


def test_inaccessible_directory(tmp_path, monkeypatch):
    monkeypatch.setattr("harness.workspaces.inspection.os.access", lambda *args: False)
    with pytest.raises(HTTPException) as error:
        WorkspaceInspector(tmp_path)
    assert error.value.status_code == 403


def test_git_unavailable(tmp_path, monkeypatch):
    monkeypatch.setattr("harness.workspaces.git.shutil.which", lambda _: None)
    result = WorkspaceInspector(tmp_path).inspect()
    assert not result.git_available
    assert not result.is_git_repo


def test_endpoint_contract(tmp_path):
    from fastapi.testclient import TestClient
    from harness.api.app import create_app

    client = TestClient(create_app())
    response = client.post("/workspaces/inspect", json={"path": str(tmp_path)})
    assert response.status_code == 200
    assert set(response.json()) == {"path", "git_available", "is_git_repo", "branch"}
    assert client.post("/workspaces/inspect", json={"path": ""}).status_code == 422
