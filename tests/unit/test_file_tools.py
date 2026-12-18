from pathlib import Path

from harness.tools import build_default_registry
from harness.types import ToolCall


def test_default_registry_without_workspace_is_empty() -> None:
    registry = build_default_registry()
    assert registry.names() == []


def test_default_registry_with_workspace_registers_file_tools(tmp_path: Path) -> None:
    registry = build_default_registry(workspace=tmp_path)
    assert registry.names() == ["git_diff", "git_log", "git_show", "git_status", "glob_files", "list_files", "read_file", "read_files", "search_files"]


def test_list_files_lists_workspace_entries(sample_workspace: Path) -> None:
    registry = build_default_registry(workspace=sample_workspace)
    result = registry.execute(ToolCall(id="c1", name="list_files", arguments={"path": "."}))

    assert result.error is None
    assert isinstance(result.result, dict)
    assert "main.py" in result.result["entries"]
    assert "README.md" in result.result["entries"]


def test_read_file_returns_file_content(sample_workspace: Path) -> None:
    registry = build_default_registry(workspace=sample_workspace)
    result = registry.execute(
        ToolCall(id="c2", name="read_file", arguments={"path": "main.py"})
    )

    assert result.error is None
    assert isinstance(result.result, str)
    assert "def greet(name):" in result.result


def test_read_file_rejects_path_escape(sample_workspace: Path) -> None:
    registry = build_default_registry(workspace=sample_workspace)
    result = registry.execute(
        ToolCall(id="c3", name="read_file", arguments={"path": "../README.md"})
    )

    assert result.result is None
    assert result.error is not None
    assert "escapes workspace" in result.error


def test_list_files_rejects_missing_directory(sample_workspace: Path) -> None:
    registry = build_default_registry(workspace=sample_workspace)
    result = registry.execute(
        ToolCall(id="c4", name="list_files", arguments={"path": "nope"})
    )

    assert result.result is None
    assert result.error is not None
    assert "not found" in result.error.lower()


def test_search_files_finds_matching_source_by_regex(sample_workspace: Path) -> None:
    registry = build_default_registry(workspace=sample_workspace)
    result = registry.execute(
        ToolCall(
            id="c5",
            name="search_files",
            arguments={"pattern": r"^def greet\("},
        )
    )

    assert result.error is None
    assert isinstance(result.result, dict)
    assert result.result["matches"]
    paths = {row["path"] for row in result.result["matches"]}
    assert "main.py" in paths
    assert any("greet" in str(row["text"]) for row in result.result["matches"])


def test_search_files_rejects_invalid_regex(sample_workspace: Path) -> None:
    registry = build_default_registry(workspace=sample_workspace)
    result = registry.execute(
        ToolCall(id="c6", name="search_files", arguments={"pattern": "("})
    )

    assert result.result is None
    assert result.error is not None
    assert "invalid regex" in result.error


def test_search_files_rejects_path_escape(sample_workspace: Path) -> None:
    registry = build_default_registry(workspace=sample_workspace)
    result = registry.execute(
        ToolCall(
            id="c7",
            name="search_files",
            arguments={"pattern": "greet", "path": "../"},
        )
    )

    assert result.result is None
    assert result.error is not None
    assert "escapes workspace" in result.error
