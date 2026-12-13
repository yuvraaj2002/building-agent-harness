"""Direct checks for resolve_in_workspace (path sandbox)."""

from pathlib import Path

import pytest

from harness.tools.registry import ToolRegistry


def test_resolve_relative_file_under_root(sample_workspace: Path) -> None:
    got = ToolRegistry.resolve_in_workspace(sample_workspace, "main.py")
    assert got == (sample_workspace / "main.py").resolve()


def test_resolve_dot_is_root(sample_workspace: Path) -> None:
    got = ToolRegistry.resolve_in_workspace(sample_workspace, ".")
    assert got == sample_workspace.resolve()


def test_reject_parent_escape(sample_workspace: Path) -> None:
    with pytest.raises(ValueError, match="escapes workspace"):
        ToolRegistry.resolve_in_workspace(sample_workspace, "../README.md")


def test_reject_absolute_escape_via_resolve(sample_workspace: Path) -> None:
    # Absolute paths join oddly; resolve + relative_to still must stay in root.
    with pytest.raises(ValueError, match="escapes workspace"):
        ToolRegistry.resolve_in_workspace(sample_workspace, "/etc/passwd")


if __name__ == "__main__":
    root = Path(__file__).resolve().parents[2]
    cases = [".", "pyproject.toml", "README.md", "../README.md", "/etc/passwd"]

    print()
    print(f"  workspace root: {root}")
    print(f"  {'relative path':<20}  result")
    print(f"  {'-' * 20}  {'-' * 48}")

    for rel in cases:
        try:
            path = ToolRegistry.resolve_in_workspace(root, rel)
            print(f"  {rel:<20}  OK  → {path}")
        except ValueError as exc:
            print(f"  {rel:<20}  BLOCKED  ({exc})")

    print()
