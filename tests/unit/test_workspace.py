"""Direct checks for resolve_in_workspace (path sandbox)."""

from pathlib import Path

import pytest

from harness.tools.registry import ToolRegistry

FIXTURE = Path(__file__).resolve().parents[2] / "fixtures" / "calculator"


def test_resolve_relative_file_under_root() -> None:
    got = ToolRegistry.resolve_in_workspace(FIXTURE, "calculator.py")
    assert got == (FIXTURE / "calculator.py").resolve()


def test_resolve_dot_is_root() -> None:
    got = ToolRegistry.resolve_in_workspace(FIXTURE, ".")
    assert got == FIXTURE.resolve()


def test_reject_parent_escape() -> None:
    with pytest.raises(ValueError, match="escapes workspace"):
        ToolRegistry.resolve_in_workspace(FIXTURE, "../README.md")


def test_reject_absolute_escape_via_resolve() -> None:
    # Absolute paths join oddly; resolve + relative_to still must stay in root.
    with pytest.raises(ValueError, match="escapes workspace"):
        ToolRegistry.resolve_in_workspace(FIXTURE, "/etc/passwd")


if __name__ == "__main__":
    root = FIXTURE.resolve()
    cases = [".", "calculator.py", "README.md", "../README.md", "/etc/passwd"]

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
