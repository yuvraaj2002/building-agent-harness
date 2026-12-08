import subprocess

import pytest
from fastapi import HTTPException

from harness.api.routes.workspaces import inspect_workspace


def git(repo, *args):
    return subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True)


@pytest.fixture
def repo(tmp_path):
    git(tmp_path, "init")
    git(tmp_path, "config", "user.email", "test@example.com")
    git(tmp_path, "config", "user.name", "Test")
    return tmp_path


def test_unborn_and_clean(repo):
    assert inspect_workspace(str(repo)).head is None
    (repo / "a").write_text("initial")
    git(repo, "add", ".")
    git(repo, "commit", "-m", "initial")
    result = inspect_workspace(str(repo))
    assert result.head == git(repo, "rev-parse", "HEAD").stdout.decode().strip()
    assert not result.dirty


def test_staged_unstaged_untracked_rename_and_nested_selection(repo):
    (repo / "old").write_text("initial")
    git(repo, "add", ".")
    git(repo, "commit", "-m", "initial")
    git(repo, "mv", "old", "renamed")
    (repo / "renamed").write_text("edited")
    (repo / "new\nfile").write_text("untracked")
    (repo / "nested").mkdir()
    result = inspect_workspace(str(repo / "nested"))
    assert result.repository_root == str(repo.resolve())
    assert result.staged == ["renamed"]
    assert result.unstaged == ["renamed"]
    assert result.untracked == ["new\nfile"]
    assert result.dirty


def test_invalid_directory(tmp_path):
    with pytest.raises(HTTPException) as error:
        inspect_workspace(str(tmp_path))
    assert error.value.status_code == 400


def test_endpoint_contract(repo):
    from fastapi.testclient import TestClient
    from harness.api.app import create_app

    client = TestClient(create_app())
    response = client.post("/workspaces/inspect", json={"path": str(repo)})
    assert response.status_code == 200
    assert response.json()["head"] is None
    assert client.post("/workspaces/inspect", json={"path": ""}).status_code == 422
