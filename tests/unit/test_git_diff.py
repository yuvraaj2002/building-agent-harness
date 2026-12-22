import subprocess
from pathlib import Path

import pytest

from harness.tools import from_workspace
from harness.types import ToolCall


def _git(cwd: Path, *args: str) -> None:
    completed = subprocess.run(
        ["git", "-C", str(cwd), *args],
        check=True,
        capture_output=True,
        text=True,
    )
    assert completed.returncode == 0


@pytest.fixture
def git_workspace(tmp_path: Path) -> Path:
    root = tmp_path / "repo"
    root.mkdir()
    _git(root, "init")
    _git(root, "config", "user.email", "test@example.com")
    _git(root, "config", "user.name", "Test")
    (root / "hello.py").write_text("print('hi')\n", encoding="utf-8")
    _git(root, "add", "hello.py")
    _git(root, "commit", "-m", "init")
    return root


def test_git_diff_reports_unstaged_change(git_workspace: Path) -> None:
    (git_workspace / "hello.py").write_text("print('hello')\n", encoding="utf-8")
    registry = from_workspace(workspace=git_workspace)

    result = registry.execute(ToolCall(id="d1", name="git_diff", arguments={}))

    assert result.error is None
    assert isinstance(result.result, str)
    assert "hello.py" in result.result
    assert "-print('hi')" in result.result or "-print(\"hi\")" in result.result
    assert "+print('hello')" in result.result or "+print(\"hello\")" in result.result


def test_git_diff_uses_the_workspace_despite_inherited_git_dir(git_workspace, monkeypatch):
    (git_workspace / "hello.py").write_text("workspace change\n")
    monkeypatch.setenv("GIT_DIR", str(git_workspace / "missing-git-directory"))
    result = from_workspace(git_workspace).execute(ToolCall(id="diff", name="git_diff"))
    assert result.error is None
    assert "+workspace change" in result.result


def test_git_diff_empty_when_clean(git_workspace: Path) -> None:
    registry = from_workspace(workspace=git_workspace)
    result = registry.execute(ToolCall(id="d2", name="git_diff", arguments={}))

    assert result.error is None
    assert isinstance(result.result, str)
    assert "no unstaged changes" in result.result


def test_git_diff_staged(git_workspace: Path) -> None:
    (git_workspace / "hello.py").write_text("print('staged')\n", encoding="utf-8")
    _git(git_workspace, "add", "hello.py")
    registry = from_workspace(workspace=git_workspace)

    result = registry.execute(
        ToolCall(id="d3", name="git_diff", arguments={"staged": True})
    )

    assert result.error is None
    assert isinstance(result.result, str)
    assert "hello.py" in result.result
    assert "staged" in result.result


def test_git_diff_rejects_escape(git_workspace: Path) -> None:
    registry = from_workspace(workspace=git_workspace)
    result = registry.execute(
        ToolCall(id="d4", name="git_diff", arguments={"path": "../"})
    )

    assert result.result is None
    assert result.error is not None
    assert "escapes workspace" in result.error


def test_git_diff_requires_git_work_tree(tmp_path: Path) -> None:
    plain = tmp_path / "plain"
    plain.mkdir()
    (plain / "a.txt").write_text("x\n", encoding="utf-8")
    registry = from_workspace(workspace=plain)

    result = registry.execute(ToolCall(id="d5", name="git_diff", arguments={}))

    assert result.result is None
    assert result.error is not None
    assert "git work tree" in result.error


def test_git_diff_cannot_use_top_pathspec_to_escape_nested_workspace(git_workspace):
    nested = git_workspace / 'nested'
    nested.mkdir()
    (nested / 'local.txt').write_text('local\n')
    _git(git_workspace, 'add', 'nested/local.txt')
    _git(git_workspace, 'commit', '-m', 'nested fixture')
    (git_workspace / 'hello.py').write_text('outside nested workspace\n')
    result = from_workspace(nested).execute(ToolCall(
        id='magic', name='git_diff', arguments={'path': ':(top)hello.py'}))
    assert result.error is None
    assert 'outside nested workspace' not in result.result
    assert 'no unstaged changes' in result.result


def test_large_git_diff_is_truncated(git_workspace: Path) -> None:
    (git_workspace / 'hello.py').write_text('changed\n' * 100_000)
    result = from_workspace(git_workspace).execute(ToolCall(
        id='large', name='git_diff', arguments={'max_bytes': 100}))
    assert result.error is None
    assert '[truncated: output exceeded 100 bytes]' in result.result
    assert len(result.result) < 200
