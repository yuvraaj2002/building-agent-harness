import subprocess

import pytest

from harness.tools.registry import ToolRegistry
from harness.types import ToolCall


def invoke(registry, name, **arguments):
    return registry.execute(ToolCall(id="test", name=name, arguments=arguments))


@pytest.fixture
def workspace(tmp_path):
    (tmp_path / "src").mkdir()
    (tmp_path / "src/a.py").write_text("one\ntwo\nthree\n")
    (tmp_path / "src/b.py").write_text("hello")
    (tmp_path / "node_modules").mkdir()
    (tmp_path / "node_modules/hidden.py").write_text("ignored")
    return tmp_path


def test_glob_pages_and_skips_dependencies(workspace):
    registry = ToolRegistry.from_workspace(workspace)
    first = invoke(registry, "glob_files", pattern="*.py", limit=1)
    assert first.error is None
    assert first.result["paths"] == ["src/a.py"]
    assert first.result["next_offset"] == 1
    second = invoke(registry, "glob_files", pattern="*.py", offset=1)
    assert second.result["paths"] == ["src/b.py"]
    assert second.result["next_offset"] is None


def test_batch_ranges_and_independent_errors(workspace):
    result = invoke(ToolRegistry.from_workspace(workspace), "read_files", files=[
        {"path": "src/a.py", "start_line": 2, "end_line": 2},
        {"path": "missing"}, {"path": "../outside"},
    ])
    assert result.error is None
    assert result.result["files"][0]["content"] == "two\n"
    assert result.result["files"][1]["error_code"] == "not_found"
    assert result.result["files"][2]["error_code"] == "path_outside_workspace"


def test_batch_binary_and_byte_cap(workspace):
    (workspace / "binary").write_bytes(b"a\x00b")
    result = invoke(ToolRegistry.from_workspace(workspace), "read_files",
                    files=[{"path": "src/a.py"}, {"path": "binary"}], max_bytes_per_file=3)
    assert result.result["files"][0]["content"].startswith("one")
    assert "truncated" in result.result["files"][0]["content"]
    assert result.result["files"][1]["error_code"] == "binary_file"


def test_batch_byte_pages(workspace):
    registry = ToolRegistry.with_workspace_tools(workspace)
    first = invoke(registry, "read_files", files=[{"path": "src/b.py", "byte_offset": 0}], max_bytes_per_file=2)
    page = first.result["files"][0]["content"]
    assert page == {"text": "he", "byte_offset": 0, "next_byte_offset": 2}
    last = invoke(registry, "read_files", files=[{"path": "src/b.py", "byte_offset": page["next_byte_offset"]}])
    assert last.result["files"][0]["content"] == {"text": "llo", "byte_offset": 2, "next_byte_offset": None}


@pytest.mark.parametrize("name,args", [
    ("glob_files", {"pattern": "*.py", "path": ".."}),
    ("git_log", {"path": ".."}),
])
def test_containment(workspace, name, args):
    assert invoke(ToolRegistry.from_workspace(workspace), name, **args).error_code == "path_outside_workspace"


def test_symlinks_not_followed(workspace, tmp_path):
    outside = workspace.parent / (workspace.name + "-outside")
    outside.mkdir()
    (outside / "secret.py").write_text("secret")
    (workspace / "escape").symlink_to(outside, target_is_directory=True)
    (workspace / "secret.py").symlink_to(outside / "secret.py")
    registry = ToolRegistry.from_workspace(workspace)
    assert invoke(registry, "glob_files", pattern="*.py").result["paths"] == ["src/a.py", "src/b.py"]
    batch = invoke(registry, "read_files", files=[{"path": "secret.py"}])
    assert batch.result["files"][0]["error_code"] == "path_outside_workspace"


@pytest.mark.parametrize("name,args", [
    ("glob_files", {"pattern": "*.py", "limit": 201}),
    ("read_files", {"files": []}),
    ("read_files", {"files": [{"path": "x"}] * 11}),
    ("read_files", {"files": [{"path": "x"}], "max_bytes_per_file": 4001}),
    ("git_log", {"limit": 51}),
    ("git_log", {"offset": -1}),
])
def test_schema_bounds(workspace, name, args):
    assert invoke(ToolRegistry.from_workspace(workspace), name, **args).error_code == "invalid_arguments"


def test_registry_without_workspace_is_empty():
    assert ToolRegistry.with_workspace_tools(allow_edits=True).specs() == []


@pytest.mark.parametrize("git_enabled", [False, True])
@pytest.mark.parametrize("allow_edits", [False, True])
def test_registry_gates(workspace, git_enabled, allow_edits):
    registry = ToolRegistry.with_workspace_tools(workspace, git_enabled=git_enabled, allow_edits=allow_edits)
    expected = {"glob_files", "list_files", "read_file", "read_files", "search_files"}
    if git_enabled:
        expected.update({"git_diff", "git_log", "git_show", "git_status"})
    if allow_edits:
        expected.add("apply_patch")
    assert {spec.name for spec in registry.specs()} == expected


def test_git_history_pagination(workspace):
    def git(*args):
        return subprocess.run(["git", "-C", str(workspace), *args], check=True, capture_output=True)
    git("init")
    git("add", "src")
    git("-c", "user.name=Test", "-c", "user.email=test@example.com", "commit", "-m", "first")
    (workspace / "src/a.py").write_text("updated")
    git("add", "src/a.py")
    git("-c", "user.name=Test", "-c", "user.email=test@example.com", "commit", "-m", "second")
    registry = ToolRegistry.from_workspace(workspace)
    first = invoke(registry, "git_log", path="src/a.py", limit=1)
    assert first.error is None
    assert first.result["commits"][0].endswith("\tsecond")
    assert first.result["next_offset"] == 1
    second = invoke(registry, "git_log", path="src/a.py", offset=1, limit=1)
    assert second.result["commits"][0].endswith("\tfirst")
    assert second.result["next_offset"] is None


def test_git_log_byte_cap_skips_partial_record_and_resumes(workspace, monkeypatch):
    monkeypatch.setattr(
        "harness.tools.git_log.capture_bounded", lambda *_: (-9, b"complete row\npartial", b"", True),
    )
    registry = ToolRegistry.with_workspace_tools(workspace)
    page = invoke(registry, "git_log", offset=2).result
    assert page["commits"] == ["complete row"]
    assert page["next_offset"] == 3
    assert page["truncated"] is True


def test_git_log_does_not_offer_out_of_range_continuation(workspace, monkeypatch):
    from harness.tools.tool_limits import ToolLimits

    monkeypatch.setattr(
        "harness.tools.git_log.capture_bounded", lambda *_: (0, b"row\nlookahead\n", b"", False),
    )
    registry = ToolRegistry.with_workspace_tools(workspace)
    page = invoke(registry, "git_log", offset=ToolLimits.GIT_LOG_MAX_OFFSET, limit=1).result
    assert page["commits"] == ["row"]
    assert page["next_offset"] is None
    assert page["truncated"] is True
