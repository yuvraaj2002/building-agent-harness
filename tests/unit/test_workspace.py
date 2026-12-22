"""Direct checks for session-bound Workspace.resolve containment."""

from dataclasses import FrozenInstanceError
from pathlib import Path

import pytest

from harness.workspaces.paths import Workspace


def test_resolve_relative_file_under_root(sample_workspace: Path) -> None:
    got = Workspace(sample_workspace).resolve("main.py")
    assert got == (sample_workspace / "main.py").resolve()


def test_resolve_dot_is_root(sample_workspace: Path) -> None:
    got = Workspace(sample_workspace).resolve(".")
    assert got == sample_workspace.resolve()


def test_reject_parent_escape(sample_workspace: Path) -> None:
    with pytest.raises(ValueError, match="escapes workspace"):
        Workspace(sample_workspace).resolve("../README.md")


def test_reject_absolute_escape_via_resolve(sample_workspace: Path) -> None:
    # Absolute paths join oddly; resolve + relative_to still must stay in root.
    with pytest.raises(ValueError, match="escapes workspace"):
        Workspace(sample_workspace).resolve("/etc/passwd")


def test_missing_target_is_allowed(sample_workspace: Path) -> None:
    assert Workspace(sample_workspace).resolve("missing.txt") == sample_workspace / "missing.txt"


def test_workspace_root_cannot_be_reassigned(sample_workspace: Path, tmp_path: Path) -> None:
    workspace = Workspace(sample_workspace)
    with pytest.raises(FrozenInstanceError):
        workspace.root = tmp_path


def test_workspaces_remain_isolated(tmp_path: Path) -> None:
    first = tmp_path / "first"
    second = tmp_path / "second"
    first.mkdir()
    second.mkdir()
    workspace = Workspace(first)
    other_workspace = Workspace(second)

    assert workspace.resolve("main.py") == first / "main.py"
    assert other_workspace.resolve("main.py") == second / "main.py"
    with pytest.raises(ValueError, match="escapes workspace"):
        workspace.resolve(str(second / "main.py"))
    with pytest.raises(TypeError):
        workspace.resolve("main.py", workspace=second)


def test_relative_root_is_bound_before_working_directory_changes(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)
    workspace = Workspace(Path("project"))
    monkeypatch.chdir(tmp_path.parent)
    assert workspace.resolve("main.py") == tmp_path / "project" / "main.py"


if __name__ == "__main__":
    root = Path(__file__).resolve().parents[2]
    cases = [".", "pyproject.toml", "README.md", "../README.md", "/etc/passwd"]

    print()
    print(f"  workspace root: {root}")
    print(f"  {'relative path':<20}  result")
    print(f"  {'-' * 20}  {'-' * 48}")

    workspace = Workspace(root)
    for rel in cases:
        try:
            path = workspace.resolve(rel)
            print(f"  {rel:<20}  OK  → {path}")
        except ValueError as exc:
            print(f"  {rel:<20}  BLOCKED  ({exc})")

    print()
