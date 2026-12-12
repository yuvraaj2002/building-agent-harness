import subprocess
from pathlib import Path

import pytest

from harness.tools.git_show import make_git_show
from harness.types.tool_result import ToolError


def git(directory: Path, *args: str) -> str:
    return subprocess.check_output(
        ["git", "-C", str(directory), "-c", "user.name=Test", "-c", "user.email=test@example.com", *args],
        text=True, stderr=subprocess.DEVNULL,
    ).strip()


@pytest.fixture
def repository(tmp_path: Path) -> Path:
    git(tmp_path, "init")
    nested = tmp_path / "nested"
    nested.mkdir()
    (nested / "tracked.txt").write_text("historical content\n")
    (nested / "tracked-link").symlink_to("../other.txt")
    (tmp_path / "other.txt").write_text("outside scope\n")
    git(tmp_path, "add", ".")
    git(tmp_path, "commit", "-m", "baseline")
    return tmp_path


def test_git_show_reads_versioned_file_and_scopes_patch(repository: Path) -> None:
    show = make_git_show(repository / "nested")
    (repository / "nested" / "tracked.txt").unlink()
    assert show(path="tracked.txt") == "historical content\n"
    assert show(path="tracked-link") == "../other.txt"
    patch = show()
    assert "baseline" in patch
    assert "+historical content" in patch
    assert "outside scope" not in patch
    assert "diff --git a/other.txt" not in patch


@pytest.mark.parametrize("revision", ["--all", "HEAD^", "HEAD:other.txt", "refs/heads/main"])
def test_git_show_rejects_revision_expressions(repository: Path, revision: str) -> None:
    with pytest.raises(ToolError, match="Expected HEAD"):
        make_git_show(repository)(revision=revision)


def test_git_show_rejects_path_escape_and_bounds_output(repository: Path) -> None:
    show = make_git_show(repository / "nested")
    with pytest.raises(ToolError, match="escapes workspace"):
        show(path="../other.txt")
    with pytest.raises(ToolError, match="tracked file unavailable"):
        show(path="other.txt")
    revision = git(repository, "rev-parse", "HEAD")
    assert show(revision=revision[:12], path="tracked.txt", max_bytes=3).startswith(
        "his\n\n[truncated:"
    )
