"""Contracts, behavior, and resource limits for the workspace tool registry."""

import subprocess
import sys
from inspect import Parameter, signature
from pathlib import Path
from unittest.mock import Mock

import pytest
from jsonschema import Draft202012Validator
from jsonschema.exceptions import SchemaError

from harness.process import capture_bounded
from harness.tools import ToolRegistry, from_workspace
from harness.tools.apply_patch import make_apply_patch
from harness.tools.git_show import make_git_show
from harness.tools.read_file import READ_FILE_PARAMETERS, make_read_file
from harness.tools.tool_limits import ToolLimits
from harness.types import ToolCall, ToolSpec
from harness.types.tool_result import ToolError
from harness.workspaces.paths import Workspace


# Tool registry and argument contracts


@pytest.fixture
def workspace_specs(tmp_path):
    specs = {spec.name: spec for spec in ToolRegistry.with_workspace_tools(tmp_path).specs()}
    specs['read_file'] = ToolSpec('read_file', 'Internal reader', READ_FILE_PARAMETERS, make_read_file(tmp_path))
    return specs


def test_all_builtin_tool_schemas_match_handlers(tmp_path):
    specs = ToolRegistry.with_workspace_tools(tmp_path, allow_edits=True).specs()
    assert len(specs) == 9
    assert all(spec.name != 'read_file' for spec in specs)
    for spec in specs:
        Draft202012Validator.check_schema(spec.parameters)
        assert spec.parameters['type'] == 'object', spec.name
        assert spec.parameters['additionalProperties'] is False, spec.name
        assert callable(spec.handler), spec.name
        params = signature(spec.handler).parameters
        assert set(spec.parameters['properties']) == set(params), spec.name
        assert set(spec.parameters.get('required', [])) == {
            name for name, param in params.items() if param.default is Parameter.empty
        }, spec.name


@pytest.mark.parametrize(('name', 'arguments'), [
    ('read_file', {}),
    *[('list_files', {'offset': value}) for value in (-1, True, 1.5, '2', None)],
    *[('list_files', {'limit': value}) for value in (0, 101, True, 1.5, '2', None)],
    *[('read_file', {'path': 'a', key: value})
      for key in ('start_line', 'end_line')
      for value in (0, -1, True, 1.5, '2', None, 1_000_001)],
    *[('search_files', {'pattern': 'x', 'offset': value})
      for value in (-1, True, 1.5, '2', None)],
    ('search_files', {}),
    ('read_file', {'path': None}),
    ('read_file', {'path': 123}),
    ('list_files', {'path': []}),
    ('read_file', {'path': ''}),
    ('list_files', {'path': 'x' * 4097}),
    ('search_files', {'pattern': ''}),
    ('search_files', {'pattern': 'x' * 4097}),
    ('read_file', {'path': 'a', 'max_bytes': True}),
    ('read_file', {'path': 'a', 'max_bytes': 1.0}),
    ('read_file', {'path': 'a', 'max_bytes': '10'}),
    ('read_file', {'path': 'a', 'max_bytes': 0}),
    ('read_file', {'path': 'a', 'max_bytes': -1}),
    ('read_file', {'path': 'a', 'max_bytes': 50001}),
    ('git_diff', {'staged': 'false'}),
    ('git_diff', {'staged': 1}),
    ('git_diff', {'max_bytes': 50001}),
    ('search_files', {'pattern': 'x', 'max_matches': False}),
    ('search_files', {'pattern': 'x', 'max_matches': 1.5}),
    ('search_files', {'pattern': 'x', 'max_matches': 0}),
    ('search_files', {'pattern': 'x', 'max_matches': 51}),
    *[(name, {'unexpected': 'value'}) for name in
      ('list_files', 'git_diff')],
    ('read_file', {'path': 'a', 'unexpected': True}),
    ('search_files', {'pattern': 'x', 'unexpected': True}),
])
def test_invalid_arguments_never_reach_handler(workspace_specs, name, arguments):
    spec = workspace_specs[name]
    handler = Mock(side_effect=AssertionError('handler must not run'))
    registry = ToolRegistry()
    registry.register(ToolSpec(name, spec.description, spec.parameters, handler))

    result = registry.execute(ToolCall(id='invalid', name=name, arguments=arguments))

    assert result.tool_call_id == 'invalid'
    assert result.result is None
    assert result.error.startswith('invalid arguments')
    handler.assert_not_called()


@pytest.mark.parametrize(('name', 'arguments'), [
    ('list_files', {}),
    ('list_files', {'offset': 0, 'limit': 1}),
    ('list_files', {'offset': 1000, 'limit': 100}),
    ('git_diff', {}),
    ('git_diff', {'staged': False, 'max_bytes': 1}),
    ('git_diff', {'staged': True, 'max_bytes': 50000}),
    ('read_file', {'path': 'a'}),
    ('read_file', {'path': 'a', 'max_bytes': 1}),
    ('read_file', {'path': 'a', 'start_line': 1, 'end_line': 1_000_000}),
    ('search_files', {'pattern': 'x', 'offset': 0}),
    ('search_files', {'pattern': 'x', 'offset': 1_000_001}),
    ('read_file', {'path': 'a', 'max_bytes': 50000}),
    ('search_files', {'pattern': 'x'}),
    ('search_files', {'pattern': 'x', 'max_matches': 1}),
    ('search_files', {'pattern': 'x', 'max_matches': 50}),
])
def test_valid_arguments_reach_handler_unchanged(workspace_specs, name, arguments):
    spec = workspace_specs[name]
    handler = Mock(return_value='ok')
    registry = ToolRegistry()
    registry.register(ToolSpec(name, spec.description, spec.parameters, handler))

    result = registry.execute(ToolCall(id='valid', name=name, arguments=arguments))

    assert result.error is None
    assert result.result == 'ok'
    handler.assert_called_once_with(**arguments)


def test_registry_rejects_invalid_schema():
    registry = ToolRegistry()
    with pytest.raises(SchemaError):
        registry.register(ToolSpec('broken', '', {'type': 'invalid'}, Mock()))


def test_unknown_tool_is_rejected():
    result = ToolRegistry().execute(ToolCall(id='unknown', name='shell'))
    assert result.tool_call_id == 'unknown'
    assert 'unknown tool' in result.error


# Basic workspace reads and discovery


def test_default_registry_without_workspace_is_empty() -> None:
    registry = from_workspace()
    assert registry.specs() == []


def test_default_registry_with_workspace_registers_file_tools(tmp_path: Path) -> None:
    registry = from_workspace(workspace=tmp_path)
    assert [spec.name for spec in registry.specs()] == [
        "git_diff", "git_log", "git_show", "git_status", "glob_files",
        "list_files", "read_files", "search_files",
    ]


def test_list_files_lists_workspace_entries(sample_workspace: Path) -> None:
    registry = from_workspace(workspace=sample_workspace)
    result = registry.execute(ToolCall(id="c1", name="list_files", arguments={"path": "."}))

    assert result.error is None
    assert isinstance(result.result, dict)
    assert "main.py" in result.result["entries"]
    assert "README.md" in result.result["entries"]


def test_read_files_returns_single_file_content(sample_workspace: Path) -> None:
    registry = from_workspace(workspace=sample_workspace)
    result = registry.execute(
        ToolCall(id="c2", name="read_files", arguments={"files": [{"path": "main.py"}]})
    )

    assert result.error is None
    assert "def greet(name):" in result.result["files"][0]["content"]


def test_read_files_rejects_path_escape(sample_workspace: Path) -> None:
    registry = from_workspace(workspace=sample_workspace)
    result = registry.execute(
        ToolCall(id="c3", name="read_files", arguments={"files": [{"path": "../README.md"}]})
    )

    assert result.error is None
    item = result.result["files"][0]
    assert item["content"] is None
    assert "escapes workspace" in item["error"]


def test_list_files_rejects_missing_directory(sample_workspace: Path) -> None:
    registry = from_workspace(workspace=sample_workspace)
    result = registry.execute(
        ToolCall(id="c4", name="list_files", arguments={"path": "nope"})
    )

    assert result.result is None
    assert result.error is not None
    assert "not found" in result.error.lower()


def test_search_files_finds_matching_source_by_regex(sample_workspace: Path) -> None:
    registry = from_workspace(workspace=sample_workspace)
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
    registry = from_workspace(workspace=sample_workspace)
    result = registry.execute(
        ToolCall(id="c6", name="search_files", arguments={"pattern": "("})
    )

    assert result.result is None
    assert result.error is not None
    assert "invalid regex" in result.error


def test_search_files_rejects_path_escape(sample_workspace: Path) -> None:
    registry = from_workspace(workspace=sample_workspace)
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


# Internal UTF-8 reader


def read(tmp_path, **arguments):
    registry = ToolRegistry()
    registry.register(ToolSpec('read_file', 'Internal reader', READ_FILE_PARAMETERS, make_read_file(tmp_path)))
    return registry.execute(ToolCall(
        id='read', name='read_file', arguments={'path': 'text', **arguments}))


@pytest.mark.parametrize(('arguments', 'expected'), [
    ({'start_line': 2, 'end_line': 3}, 'two\nthree\n'),
    ({'start_line': 3}, 'three\nfour'),
    ({'end_line': 2}, 'one\ntwo\n'),
    ({'start_line': 4, 'end_line': 4}, 'four'),
    ({'start_line': 9}, ''),
    ({'start_line': 3, 'end_line': 20}, 'three\nfour'),
])
def test_inclusive_ranges(tmp_path, arguments, expected):
    (tmp_path / 'text').write_text('one\ntwo\nthree\nfour')
    result = read(tmp_path, **arguments)
    assert result.error is None
    assert result.result == expected


@pytest.mark.parametrize('arguments', [
    {'start_line': 0}, {'end_line': -1}, {'start_line': True},
    {'end_line': 2.0}, {'start_line': '2'}, {'start_line': 1_000_001},
    {'start_line': 3, 'end_line': 2},
])
def test_invalid_line_arguments(tmp_path, arguments):
    (tmp_path / 'text').write_text('one\ntwo\n')
    assert read(tmp_path, **arguments).error_code == 'invalid_arguments'


def test_range_cap_handles_utf8_and_crlf(tmp_path):
    (tmp_path / 'text').write_bytes('skip\r\na€z\r\nlast'.encode())
    result = read(tmp_path, start_line=2, end_line=2, max_bytes=2)
    assert result.error is None
    assert result.result == 'a\n\n[truncated: selected lines exceed 2 bytes]'
    assert read(tmp_path, start_line=2, end_line=2).result == 'a€z\r\n'


def test_late_lines_stream_long_prefix_without_unbounded_reads(tmp_path, monkeypatch):
    (tmp_path / 'text').write_bytes(b'x' * 200_000 + b'\ntarget\n' + b'z' * 200_000)
    original = Path.open
    reads = []

    class Guard:
        def __init__(self, stream):
            self.stream = stream
        def __enter__(self):
            return self
        def __exit__(self, *args):
            self.stream.close()
        def read(self, size=-1):
            assert 0 < size <= 8192
            reads.append(size)
            return self.stream.read(size)

    monkeypatch.setattr(Path, 'open', lambda path, *a, **kw: Guard(original(path, *a, **kw)))
    result = read(tmp_path, start_line=2, end_line=2)
    assert result.error is None
    assert result.result == 'target\n'
    assert 1 < len(reads) < 30


def test_empty_file_and_trailing_newline(tmp_path):
    (tmp_path / 'text').write_bytes(b'')
    assert read(tmp_path, end_line=1).result == ''
    (tmp_path / 'text').write_bytes(b'a\n')
    assert read(tmp_path, start_line=2).result == ''


def test_byte_pages_reassemble_long_line_without_splitting_utf8(tmp_path):
    text = 'abc€z😀w' * 100
    (tmp_path / 'text').write_bytes(text.encode())
    parts = []
    offset = 0
    while offset is not None:
        response = read(tmp_path, byte_offset=offset, max_bytes=5)
        assert response.error is None
        page = response.result
        assert page['byte_offset'] == offset
        parts.append(page['text'])
        offset = page['next_byte_offset']
        if offset is not None:
            assert offset == sum(len(part.encode()) for part in parts)
    assert ''.join(parts) == text
    assert read(tmp_path, byte_offset=len(text.encode())).result['next_byte_offset'] is None


def test_byte_page_requires_progress_and_cannot_mix_with_line_mode(tmp_path):
    (tmp_path / 'text').write_bytes('€a'.encode())
    assert read(tmp_path, byte_offset=0, max_bytes=2).error_code == 'invalid_arguments'
    assert read(tmp_path, byte_offset=0, start_line=1).error_code == 'invalid_arguments'
    assert read(tmp_path, byte_offset=-1).error_code == 'invalid_arguments'


# Directory listing pagination


def listing(root, **arguments):
    return from_workspace(root).execute(ToolCall(
        id='page', name='list_files', arguments=arguments))


def test_pages_have_no_gaps_and_preserve_directory_markers(tmp_path):
    for name in ('a', 'b', 'c', 'd'):
        (tmp_path / name).touch()
    (tmp_path / 'e').mkdir()
    page = listing(tmp_path, limit=2).result
    entries = page['entries']
    assert page['next_offset'] == 2
    page = listing(tmp_path, limit=2, offset=page['next_offset']).result
    entries += page['entries']
    assert page['next_offset'] == 4
    page = listing(tmp_path, limit=2, offset=page['next_offset']).result
    entries += page['entries']
    assert entries == ['a', 'b', 'c', 'd', 'e/']
    assert page['next_offset'] is None


def test_default_limit_and_exact_full_last_page(tmp_path):
    for index in range(102):
        (tmp_path / f'{index:03}').touch()
    page = listing(tmp_path).result
    assert len(page['entries']) == 100
    assert page['next_offset'] == 100
    last = listing(tmp_path, offset=100, limit=2).result
    assert last == {'entries': ['100', '101'], 'next_offset': None}
    assert listing(tmp_path, offset=999).result == {'entries': [], 'next_offset': None}


def test_outside_links_do_not_consume_offsets(tmp_path):
    root = tmp_path / 'root'
    root.mkdir()
    outside = tmp_path / 'outside'
    outside.touch()
    (root / 'a').symlink_to(outside)
    (root / 'b').touch()
    (root / 'c').touch()
    assert listing(root, limit=1).result == {'entries': ['b'], 'next_offset': 1}
    assert listing(root, limit=1, offset=1).result == {'entries': ['c'], 'next_offset': None}


def test_empty_directory(tmp_path):
    assert listing(tmp_path).result == {'entries': [], 'next_offset': None}


@pytest.mark.parametrize('arguments', [
    {'offset': -1}, {'offset': True}, {'offset': 1.0}, {'offset': '1'},
    {'limit': 0}, {'limit': 101}, {'limit': False}, {'limit': 1.5}, {'limit': '2'},
])
def test_invalid_pagination_arguments(tmp_path, arguments):
    assert listing(tmp_path, **arguments).error_code == 'invalid_arguments'


# Text search pagination


def search(root: Path, **arguments):
    result = from_workspace(root).execute(ToolCall(
        id="page", name="search_files", arguments={"pattern": "match", **arguments}))
    assert result.error is None
    return result.result


def test_pages_cross_files_without_missing_or_duplicate_matches(tmp_path):
    (tmp_path / "a.txt").write_text("match one\nother\nmatch two\nmatch three\n")
    (tmp_path / "b.txt").write_text("match four\nmatch five\n")
    all_matches = []
    page = search(tmp_path, max_matches=2)
    while True:
        all_matches.extend(page["matches"])
        if page["next_offset"] is None:
            break
        page = search(tmp_path, max_matches=2, offset=page["next_offset"])
    assert [(m["path"], m["line"]) for m in all_matches] == [
        ("a.txt", 1), ("a.txt", 3), ("a.txt", 4), ("b.txt", 1), ("b.txt", 2)]


def test_exact_full_last_page_has_no_continuation(tmp_path):
    (tmp_path / "a").write_text("match\nmatch\n")
    page = search(tmp_path, max_matches=2)
    assert len(page["matches"]) == 2
    assert page["next_offset"] is None


def test_empty_and_out_of_range_offsets(tmp_path):
    (tmp_path / "a").write_text("match\n")
    assert search(tmp_path, offset=2)["matches"] == []
    assert search(tmp_path, offset=10**20)["next_offset"] is None
    assert search(tmp_path, pattern="absent")["matches"] == []


@pytest.mark.parametrize("offset", [-1, 1.0, True, "1"])
def test_offset_validated_before_execution(tmp_path, offset):
    result = from_workspace(tmp_path).execute(ToolCall(
        id="invalid", name="search_files", arguments={"pattern": "match", "offset": offset}))
    assert result.error_code == "invalid_arguments"


def test_search_finds_matches_past_old_file_prefix_limit(tmp_path):
    (tmp_path / "a").write_bytes(b"match first\n" + b"irrelevant filler\n" * 4000 + b"match after 50K\n")
    page = search(tmp_path, max_matches=1)
    assert page["matches"][0]["line"] == 1
    assert page["next_offset"] == 1
    last = search(tmp_path, max_matches=1, offset=page["next_offset"])
    assert last["matches"] == [{"path": "a", "line": 4002, "text": "match after 50K"}]
    assert last["next_offset"] is None
    assert not last["incomplete"]


def test_search_bounds_long_line_snippets_and_handles_newlines_in_paths(tmp_path):
    (tmp_path / "long\nname").write_text("x" * 60_000 + "match at the end\n")
    page = search(tmp_path)
    row, = page["matches"]
    assert row["path"] == "long\nname"
    assert row["line"] == 1
    assert row["snippet_truncated"]
    assert len(row["text"]) <= ToolLimits.SEARCH_SNIPPET_CHARS
    assert not page["incomplete"]


def test_order_case_collision_is_stable(tmp_path):
    # Valid on case-sensitive filesystems too; normal lexical tiebreak is deterministic.
    (tmp_path / "z").write_text("match\n")
    (tmp_path / "a").write_text("match\n")
    first = search(tmp_path, max_matches=1)
    assert first["matches"][0]["path"] == "a"
    assert search(tmp_path, max_matches=1, offset=first["next_offset"])["matches"][0]["path"] == "z"


def test_search_line_numbers_use_lf_boundaries(tmp_path):
    (tmp_path / "a").write_bytes("match first\r\nembedded\u2028match separator\rstandalone\nmatch third\n".encode())
    page = search(tmp_path)
    assert [row["line"] for row in page["matches"]] == [1, 2, 3]
    assert "\u2028" in page["matches"][1]["text"]
    assert "\rstandalone" in page["matches"][1]["text"]
    assert search(tmp_path, pattern="^match first$")["matches"][0]["line"] == 1


def test_search_respects_ignore_rules_and_skips_dependency_trees(tmp_path):
    dependencies = tmp_path / 'node_modules'
    dependencies.mkdir()
    (dependencies / 'dependency.txt').write_text('match ignored')
    (tmp_path / '.gitignore').write_text('ignored.txt\n')
    (tmp_path / 'ignored.txt').write_text('match ignored')
    (tmp_path / '.hidden').write_text('match hidden')
    (tmp_path / 'visible.txt').write_text('match visible')
    assert [row['path'] for row in search(tmp_path)['matches']] == ['visible.txt']


def test_search_supports_literal_patterns_and_glob_filters(tmp_path):
    (tmp_path / 'one.py').write_text('a.b\naxb\n')
    (tmp_path / 'two.txt').write_text('a.b\n')
    page = search(tmp_path, pattern='a.b', literal=True, glob='*.py')
    assert page['matches'] == [{'path': 'one.py', 'line': 1, 'text': 'a.b'}]


def test_search_binary_file_is_not_a_match(tmp_path):
    (tmp_path / 'binary').write_bytes(b'\0match\n')
    page = search(tmp_path, path='binary')
    assert page['matches'] == []
    assert not page['incomplete']


def test_search_reports_missing_ripgrep(tmp_path, monkeypatch):
    monkeypatch.setattr('harness.tools.search_files.shutil.which', lambda _: None)
    result = invoke(from_workspace(tmp_path), 'search_files', pattern='test')
    assert result.error_code == 'dependency_missing'


def test_search_reports_incomplete_on_timeout(tmp_path, monkeypatch):
    (tmp_path / 'a').write_text('match\n')
    monkeypatch.setattr(ToolLimits, 'SEARCH_TIMEOUT_SECONDS', 0)
    page = search(tmp_path)
    assert page['incomplete'] and page['incomplete_reason'] == 'timeout'
    assert page['next_offset'] is None


def test_no_phantom_match_after_final_lf_or_in_empty_file(tmp_path):
    (tmp_path / "empty").write_text("")
    (tmp_path / "a").write_text("line\n")
    page = search(tmp_path, pattern="^$")
    assert page["matches"] == []


# Batch reads, globbing, and Git log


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
    ("read_files", {"files": [{"path": "x"}], "max_bytes_per_file": ToolLimits.READ_MAX_BYTES + 1}),
    ("read_files", {"files": [{"path": "x"}] * 2, "max_bytes_per_file": ToolLimits.BATCH_MAX_BYTES_PER_FILE + 1}),
    ("git_log", {"limit": 51}),
    ("git_log", {"offset": -1}),
])
def test_schema_bounds(workspace, name, args):
    assert invoke(ToolRegistry.from_workspace(workspace), name, **args).error_code == "invalid_arguments"


def test_read_files_uses_larger_budget_for_one_item(workspace):
    (workspace / "large.txt").write_bytes(b"x" * (ToolLimits.READ_MAX_BYTES + 1))
    registry = ToolRegistry.with_workspace_tools(workspace)
    item = {"path": "large.txt", "byte_offset": 0}

    single = invoke(registry, "read_files", files=[item])
    assert single.error is None
    assert single.result["files"][0]["content"]["next_byte_offset"] == ToolLimits.READ_MAX_BYTES
    explicit = invoke(registry, "read_files", files=[item], max_bytes_per_file=ToolLimits.READ_MAX_BYTES)
    assert explicit.result == single.result

    batch = invoke(registry, "read_files", files=[item, item])
    assert batch.error is None
    assert [row["content"]["next_byte_offset"] for row in batch.result["files"]] == [
        ToolLimits.BATCH_MAX_BYTES_PER_FILE,
    ] * 2
    explicit_batch = invoke(
        registry, "read_files", files=[item, item], max_bytes_per_file=ToolLimits.BATCH_MAX_BYTES_PER_FILE,
    )
    assert explicit_batch.result == batch.result
    assert invoke(registry, "read_file", path="large.txt").error_code == "unknown_tool"


def test_registry_without_workspace_is_empty():
    assert ToolRegistry.with_workspace_tools(allow_edits=True).specs() == []


@pytest.mark.parametrize("git_enabled", [False, True])
@pytest.mark.parametrize("allow_edits", [False, True])
def test_registry_gates(workspace, git_enabled, allow_edits):
    registry = ToolRegistry.with_workspace_tools(workspace, git_enabled=git_enabled, allow_edits=allow_edits)
    expected = {"glob_files", "list_files", "read_files", "search_files"}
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
    monkeypatch.setattr(
        "harness.tools.git_log.capture_bounded", lambda *_: (0, b"row\nlookahead\n", b"", False),
    )
    registry = ToolRegistry.with_workspace_tools(workspace)
    page = invoke(registry, "git_log", offset=ToolLimits.GIT_LOG_MAX_OFFSET, limit=1).result
    assert page["commits"] == ["row"]
    assert page["next_offset"] is None
    assert page["truncated"] is True


# Git diff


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


# Git show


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


# Patch application


CREATE = """\
diff --git a/new/file.txt b/new/file.txt
new file mode 100644
--- /dev/null
+++ b/new/file.txt
@@ -0,0 +1 @@
+created
"""

UPDATE = """\
--- a/edit.txt
+++ b/edit.txt
@@ -1,2 +1,2 @@
 keep
-before
+after
"""

DELETE = """\
--- a/delete.txt
+++ /dev/null
@@ -1 +0,0 @@
-delete
"""


def test_rejects_oversize_result_before_publishing_any_file(tmp_path, monkeypatch):
    monkeypatch.setattr('harness.tools.apply_patch.MAX_TARGET_BYTES', 10)
    (tmp_path / 'edit.txt').write_text('keep\n')
    oversized = '--- a/edit.txt\n+++ b/edit.txt\n@@ -1 +1,2 @@\n keep\n+too large\n'

    with pytest.raises(ToolError, match='patch result exceeds'):
        make_apply_patch(tmp_path)(CREATE + oversized)

    assert (tmp_path / 'edit.txt').read_text() == 'keep\n'
    assert not (tmp_path / 'new/file.txt').exists()


def test_applies_create_update_and_delete(tmp_path):
    (tmp_path / "edit.txt").write_text("keep\nbefore\n")
    (tmp_path / "delete.txt").write_text("delete\n")

    result = make_apply_patch(tmp_path)(CREATE + UPDATE + DELETE)

    assert result["paths"] == ["new/file.txt", "edit.txt", "delete.txt"]
    assert (tmp_path / "new/file.txt").read_text() == "created\n"
    assert (tmp_path / "edit.txt").read_text() == "keep\nafter\n"
    assert not (tmp_path / "delete.txt").exists()


def test_context_mismatch_leaves_all_targets_unchanged(tmp_path):
    (tmp_path / "edit.txt").write_text("keep\nchanged\n")
    (tmp_path / "delete.txt").write_text("delete\n")

    with pytest.raises(ToolError) as error:
        make_apply_patch(tmp_path)(CREATE + UPDATE + DELETE)

    assert error.value.code == "command_failed"
    assert not (tmp_path / "new").exists()
    assert (tmp_path / "edit.txt").read_text() == "keep\nchanged\n"
    assert (tmp_path / "delete.txt").read_text() == "delete\n"


@pytest.mark.parametrize("path", ["../outside", ".GIT/config", "link/file.txt"])
def test_rejects_paths_outside_workspace_and_git_metadata(tmp_path, path):
    root = tmp_path / "workspace"
    root.mkdir()
    (tmp_path / "file.txt").write_text("outside\n")
    (root / "link").symlink_to(tmp_path, target_is_directory=True)

    with pytest.raises(ToolError) as error:
        make_apply_patch(root)(CREATE.replace("new/file.txt", path))

    assert error.value.code == "path_outside_workspace"
    assert (tmp_path / "file.txt").read_text() == "outside\n"


def test_publish_io_error_restores_earlier_write_and_created_directories(tmp_path, monkeypatch):
    (tmp_path / "edit.txt").write_text("keep\nbefore\n")
    original_replace = Path.replace

    def fail_edit(source, target):
        if target.name == "edit.txt" and source.parent.name == "staged":
            raise OSError("simulated write failure")
        return original_replace(source, target)

    monkeypatch.setattr(Path, "replace", fail_edit)
    with pytest.raises(ToolError) as error:
        make_apply_patch(tmp_path)(CREATE + UPDATE)

    assert error.value.code == "io_error"
    assert not (tmp_path / "new").exists()
    assert (tmp_path / "edit.txt").read_text() == "keep\nbefore\n"


def test_symlink_added_during_publication_rolls_back_prior_files(tmp_path, monkeypatch):
    target = tmp_path / "edit.txt"
    target.write_text("keep\nbefore\n")
    original_replace = Path.replace

    def swap_edit_after_create(source, destination):
        result = original_replace(source, destination)
        if destination.name == "file.txt":
            target.unlink()
            target.symlink_to(tmp_path / "outside.txt")
        return result

    monkeypatch.setattr(Path, "replace", swap_edit_after_create)
    with pytest.raises(ToolError) as error:
        make_apply_patch(tmp_path)(CREATE + UPDATE)

    assert error.value.code == "io_error"
    assert not (tmp_path / "new").exists()
    assert target.is_symlink()
    assert not (tmp_path / "outside.txt").exists()


# Workspace containment


@pytest.fixture
def linked_workspace(tmp_path):
    root = tmp_path / 'workspace'
    root.mkdir()
    (root / 'inside.txt').write_text('inside evidence\n')
    outside = tmp_path / 'outside'
    outside.mkdir()
    (outside / 'secret.txt').write_text('outside secret\n')
    (root / 'file-link').symlink_to(outside / 'secret.txt')
    (root / 'dir-link').symlink_to(outside, target_is_directory=True)
    (root / 'safe-link').symlink_to(root / 'inside.txt')
    return root


@pytest.mark.parametrize('name', ['read_files', 'list_files', 'search_files', 'git_diff'])
@pytest.mark.parametrize('path', [
    '../outside/secret.txt', 'file-link', 'dir-link', 'dir-link/secret.txt', None,
])
def test_tools_reject_outside_paths(linked_workspace, name, path):
    if path is None:
        path = str(linked_workspace.parent / 'outside')
    arguments = {'path': path}
    if name == 'search_files':
        arguments['pattern'] = 'secret'
    elif name == 'read_files':
        arguments = {'files': [arguments]}
    result = from_workspace(linked_workspace).execute(
        ToolCall(id='escape', name=name, arguments=arguments))
    if name == 'read_files':
        item = result.result['files'][0]
        assert item['content'] is None
        assert 'escapes workspace' in item['error']
    else:
        assert result.result is None
        assert 'escapes workspace' in result.error


def test_search_does_not_follow_discovered_links(linked_workspace):
    page = search(linked_workspace, pattern='evidence|secret')
    assert page['matches'] == [{'path': 'inside.txt', 'line': 1, 'text': 'inside evidence'}]
    assert not page['incomplete']


def test_listing_omits_outside_links(linked_workspace):
    result = from_workspace(linked_workspace).execute(
        ToolCall(id='list', name='list_files'))
    assert result.error is None
    assert 'file-link' not in result.result["entries"]
    assert 'dir-link/' not in result.result["entries"]
    assert 'inside.txt' in result.result["entries"]
    assert 'safe-link' in result.result["entries"]


@pytest.mark.parametrize('path', ['inside.txt', 'safe-link', './inside.txt', 'sub/../inside.txt'])
def test_resolution_allows_inside_paths(linked_workspace, path):
    (linked_workspace / 'sub').mkdir(exist_ok=True)
    assert Workspace(linked_workspace).resolve(path) == linked_workspace / 'inside.txt'


def test_resolution_rejects_sibling_with_shared_prefix(linked_workspace):
    sibling = linked_workspace.with_name('workspace-other')
    sibling.mkdir()
    with pytest.raises(ValueError, match='escapes workspace'):
        Workspace(linked_workspace).resolve(str(sibling))


def test_read_allows_inside_symlink(linked_workspace):
    result = from_workspace(linked_workspace).execute(ToolCall(
        id='safe', name='read_files', arguments={'files': [{'path': 'safe-link'}]}))
    assert result.error is None
    assert result.result['files'][0]['content'] == 'inside evidence\n'


# Resource limits and errors


@pytest.mark.parametrize(('name', 'arguments', 'code'), [
    ('missing_tool', {}, 'unknown_tool'),
    ('read_files', {'files': [{'path': 4}]}, 'invalid_arguments'),
    ('search_files', {'pattern': '['}, 'invalid_regex'),
])
def test_error_codes(tmp_path, name, arguments, code):
    result = from_workspace(tmp_path).execute(ToolCall(id='x', name=name, arguments=arguments))
    assert result.error_code == code
    assert result.error


@pytest.mark.parametrize(('path', 'code'), [
    ('../escape', 'path_outside_workspace'),
    ('missing', 'not_found'),
    ('.', 'wrong_path_type'),
    ('binary', 'binary_file'),
    ('invalid', 'invalid_encoding'),
])
def test_read_files_item_error_codes(tmp_path, path, code):
    (tmp_path / 'binary').write_bytes(b'\x00')
    (tmp_path / 'invalid').write_bytes(b'\xff')
    result = from_workspace(tmp_path).execute(ToolCall(
        id='x', name='read_files', arguments={'files': [{'path': path}]},
    ))
    assert result.error is None
    item = result.result['files'][0]
    assert item['error_code'] == code
    assert item['error']


def test_read_files_bounds_python_reads(tmp_path, monkeypatch):
    (tmp_path / 'large').write_bytes(b'a' * 200_000)
    original = Path.open
    reads = []

    class Guard:
        def __init__(self, stream):
            self.stream = stream
        def __enter__(self):
            return self
        def __exit__(self, *args):
            self.stream.close()
        def read(self, size=-1):
            assert 0 < size <= 50_001
            reads.append(size)
            return self.stream.read(size)

    def guarded_open(path, *args, **kwargs):
        return Guard(original(path, *args, **kwargs))

    monkeypatch.setattr(Path, 'open', guarded_open)
    registry = from_workspace(tmp_path)
    read = registry.execute(ToolCall(
        id='r', name='read_files', arguments={'files': [{'path': 'large'}], 'max_bytes_per_file': 20},
    ))
    assert read.error is None and 'truncated' in read.result['files'][0]['content']
    assert reads == [21]


def test_truncation_does_not_break_utf8(tmp_path):
    (tmp_path / 'text').write_text('a€z')
    result = from_workspace(tmp_path).execute(ToolCall(
        id='r', name='read_files', arguments={'files': [{'path': 'text'}], 'max_bytes_per_file': 2},
    ))
    assert result.error is None
    assert result.result['files'][0]['content'].startswith('a\n')


@pytest.mark.parametrize('stream', ['stdout', 'stderr'])
def test_process_capture_stops_large_output(stream):
    code, out, err, truncated = capture_bounded(
        [sys.executable, '-c', f'import sys; sys.{stream}.buffer.write(b"x" * 2_000_000)'], 100, 5)
    assert truncated
    assert len(out) <= 100 and len(err) <= 100
    assert len(out if stream == 'stdout' else err) == 100


def test_process_timeout_reaps_child():
    with pytest.raises(subprocess.TimeoutExpired):
        capture_bounded([sys.executable, '-c', 'import time; time.sleep(10)'], 100, 0.1)


# Git continuation across output limits


def collect_git_text(registry, name, *, max_bytes, **query):
    pages = []
    offset = 0
    for _ in range(100):
        result = invoke(registry, name, **query, byte_offset=offset, max_bytes=max_bytes)
        assert result.error is None, result
        page = result.result
        assert page['byte_offset'] == offset
        pages.append(page['text'])
        if page['next_byte_offset'] is None:
            assert not page['truncated']
            return ''.join(pages)
        assert page['next_byte_offset'] > offset
        offset = page['next_byte_offset']
    pytest.fail('Git tool never reached the end of the output')


def test_git_diff_byte_pages_reassemble_the_full_patch(git_workspace):
    (git_workspace / 'hello.py').write_text('€😀\n' * 25)
    registry = ToolRegistry.with_workspace_tools(git_workspace)
    query = {'path': 'hello.py', 'staged': False}
    assert collect_git_text(registry, 'git_diff', max_bytes=17, **query) == invoke(registry, 'git_diff', **query).result


def test_git_show_byte_pages_reassemble_the_full_patch(repository):
    registry = ToolRegistry.with_workspace_tools(repository)
    revision = git(repository, 'rev-parse', 'HEAD')
    expected = invoke(registry, 'git_show', revision=revision).result
    assert collect_git_text(registry, 'git_show', max_bytes=51, revision=revision) == expected


def test_git_show_file_page_can_pin_the_commit_across_head_changes(repository):
    path = 'nested/tracked.txt'
    text = 'a€😀z\n'
    (repository / path).write_text(text)
    git(repository, 'commit', '-am', 'add UTF-8 text')
    registry = ToolRegistry.with_workspace_tools(repository)
    first = invoke(registry, 'git_show', path=path, byte_offset=0, max_bytes=2).result
    assert first['text'] == 'a'
    assert first['next_byte_offset'] == 1
    (repository / path).write_text('new HEAD\n')
    git(repository, 'commit', '-am', 'replace file')
    assert git(repository, 'rev-parse', 'HEAD') != first['commit_id']
    second = invoke(registry, 'git_show', revision=first['commit_id'], path=path, byte_offset=1).result
    assert first['text'] + second['text'] == text
    assert second['next_byte_offset'] is None


def test_git_status_pages_complete_records_across_capture_boundary(git_workspace, monkeypatch):
    _git(git_workspace, 'mv', 'hello.py', 'renamed.py')
    (git_workspace / 'second.txt').write_text('untracked')
    (git_workspace / 'third.txt').write_text('untracked')
    monkeypatch.setattr(ToolLimits, 'GIT_STATUS_CAPTURE_BYTES', 36)
    registry = ToolRegistry.with_workspace_tools(git_workspace)
    offset = 0
    paths = []
    for _ in range(4):
        result = invoke(registry, 'git_status', offset=offset, limit=1)
        assert result.error is None, result
        page = result.result
        records = page['staged'] + page['unstaged'] + page['untracked']
        assert len(records) == 1
        paths.extend(records)
        if page['next_offset'] is None:
            assert not page['truncated']
            break
        assert page['next_offset'] > offset
        offset = page['next_offset']
    else:
        pytest.fail('git_status never reached the end of its records')
    assert paths == ['renamed.py', 'second.txt', 'third.txt']


def test_git_log_advances_past_one_oversized_commit(git_workspace):
    (git_workspace / 'hello.py').write_text('changed\n')
    message = git_workspace.parent / 'long-subject.txt'
    message.write_text('x' * (ToolLimits.GIT_LOG_MAX_BYTES + 100) + '\n')
    _git(git_workspace, 'commit', '-a', '-F', str(message))
    registry = ToolRegistry.with_workspace_tools(git_workspace)
    result = invoke(registry, 'git_log', limit=1)
    assert result.error is None, result
    page = result.result
    assert page['commits'][0].startswith(git(git_workspace, 'rev-parse', 'HEAD') + '\t')
    assert 'metadata omitted' in page['commits'][0]
    assert page['truncated'] and page['next_offset'] == 1
    last = invoke(registry, 'git_log', limit=1, offset=page['next_offset']).result
    assert last['commits'][0].endswith('\tinit')
    assert last['next_offset'] is None
