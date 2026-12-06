from pathlib import Path

from harness.tools import build_default_registry
from harness.types import ToolCall

FIXTURE = Path(__file__).resolve().parents[2] / "fixtures" / "calculator"


def test_default_registry_without_workspace_is_empty() -> None:
    registry = build_default_registry()
    assert registry.names() == []


def test_default_registry_with_workspace_registers_file_tools() -> None:
    registry = build_default_registry(workspace=FIXTURE)
    assert registry.names() == ["list_files", "read_file"]


def test_list_files_lists_calculator_fixture() -> None:
    registry = build_default_registry(workspace=FIXTURE)
    result = registry.execute(ToolCall(id="c1", name="list_files", arguments={"path": "."}))

    assert result.error is None
    assert isinstance(result.result, list)
    assert "calculator.py" in result.result
    assert "test_calculator.py" in result.result
    assert "README.md" in result.result


def test_read_file_returns_calculator_source() -> None:
    registry = build_default_registry(workspace=FIXTURE)
    result = registry.execute(
        ToolCall(id="c2", name="read_file", arguments={"path": "calculator.py"})
    )

    assert result.error is None
    assert isinstance(result.result, str)
    assert "def divide" in result.result
    assert "Intentionally unsafe" in result.result


def test_read_file_rejects_path_escape() -> None:
    registry = build_default_registry(workspace=FIXTURE)
    result = registry.execute(
        ToolCall(id="c3", name="read_file", arguments={"path": "../README.md"})
    )

    assert result.result is None
    assert result.error is not None
    assert "escapes workspace" in result.error


def test_list_files_rejects_missing_directory() -> None:
    registry = build_default_registry(workspace=FIXTURE)
    result = registry.execute(
        ToolCall(id="c4", name="list_files", arguments={"path": "nope"})
    )

    assert result.result is None
    assert result.error is not None
    assert "not found" in result.error.lower()
