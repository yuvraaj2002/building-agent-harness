from pathlib import Path

from harness.tools import build_default_registry
from harness.types import ToolCall

FIXTURE = Path(__file__).resolve().parents[2] / "fixtures" / "calculator"


def test_default_registry_without_workspace_is_empty() -> None:
    registry = build_default_registry()
    assert registry.names() == []


def test_default_registry_with_workspace_registers_file_tools(tmp_path: Path) -> None:
    registry = build_default_registry(workspace=tmp_path)
    assert registry.names() == ["git_diff", "git_show", "git_status", "list_files", "read_file", "search_files"]


def test_list_files_lists_calculator_fixture() -> None:
    registry = build_default_registry(workspace=FIXTURE)
    result = registry.execute(ToolCall(id="c1", name="list_files", arguments={"path": "."}))

    assert result.error is None
    assert isinstance(result.result, dict)
    assert "calculator.py" in result.result["entries"]
    assert "test_calculator.py" in result.result["entries"]
    assert "README.md" in result.result["entries"]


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


def test_search_files_finds_divide_by_regex() -> None:
    registry = build_default_registry(workspace=FIXTURE)
    result = registry.execute(
        ToolCall(
            id="c5",
            name="search_files",
            arguments={"pattern": r"def divide|ZeroDivision|Intentionally unsafe"},
        )
    )

    assert result.error is None
    assert isinstance(result.result, dict)
    assert result.result["matches"]
    paths = {row["path"] for row in result.result["matches"]}
    assert "calculator.py" in paths
    assert any("divide" in str(row["text"]) for row in result.result["matches"])


def test_search_files_rejects_invalid_regex() -> None:
    registry = build_default_registry(workspace=FIXTURE)
    result = registry.execute(
        ToolCall(id="c6", name="search_files", arguments={"pattern": "("})
    )

    assert result.result is None
    assert result.error is not None
    assert "invalid regex" in result.error


def test_search_files_rejects_path_escape() -> None:
    registry = build_default_registry(workspace=FIXTURE)
    result = registry.execute(
        ToolCall(
            id="c7",
            name="search_files",
            arguments={"pattern": "divide", "path": "../"},
        )
    )

    assert result.result is None
    assert result.error is not None
    assert "escapes workspace" in result.error
