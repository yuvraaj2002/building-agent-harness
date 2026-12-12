from pathlib import Path

import pytest

from harness.tools import build_default_registry
from harness.tools.registry import ToolRegistry
from harness.types import ToolCall


@pytest.fixture
def workspace(tmp_path):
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


@pytest.mark.parametrize('name', ['read_file', 'list_files', 'search_files', 'git_diff'])
@pytest.mark.parametrize('path', [
    '../outside/secret.txt', 'file-link', 'dir-link', 'dir-link/secret.txt',
])
def test_tools_reject_outside_paths(workspace, name, path):
    arguments = {'path': path}
    if name == 'search_files':
        arguments['pattern'] = 'secret'
    result = build_default_registry(workspace).execute(
        ToolCall(id='escape', name=name, arguments=arguments))
    assert result.result is None
    assert 'escapes workspace' in result.error


@pytest.mark.parametrize('name', ['read_file', 'list_files', 'search_files', 'git_diff'])
def test_tools_reject_absolute_outside_path(workspace, name):
    arguments = {'path': str(workspace.parent / 'outside')}
    if name == 'search_files':
        arguments['pattern'] = 'secret'
    result = build_default_registry(workspace).execute(
        ToolCall(id='absolute', name=name, arguments=arguments))
    assert 'escapes workspace' in result.error


def test_search_never_opens_discovered_outside_link(workspace, monkeypatch):
    original = Path.open
    opened = []

    def guarded_read(path, *args, **kwargs):
        resolved = path.resolve()
        assert resolved.is_relative_to(workspace)
        opened.append(resolved)
        return original(path, *args, **kwargs)

    monkeypatch.setattr(Path, 'open', guarded_read)
    result = build_default_registry(workspace).execute(ToolCall(
        id='search', name='search_files', arguments={'pattern': 'evidence|secret'}))
    assert result.error is None
    assert opened
    assert result.result["matches"]
    assert all('secret' not in row['text'] for row in result.result["matches"])


def test_listing_omits_outside_links(workspace):
    result = build_default_registry(workspace).execute(
        ToolCall(id='list', name='list_files'))
    assert result.error is None
    assert 'file-link' not in result.result["entries"]
    assert 'dir-link/' not in result.result["entries"]
    assert 'inside.txt' in result.result["entries"]
    assert 'safe-link' in result.result["entries"]


@pytest.mark.parametrize('path', ['inside.txt', 'safe-link', './inside.txt', 'sub/../inside.txt'])
def test_resolution_allows_inside_paths(workspace, path):
    (workspace / 'sub').mkdir(exist_ok=True)
    assert ToolRegistry.resolve_in_workspace(workspace, path) == workspace / 'inside.txt'


def test_resolution_rejects_sibling_with_shared_prefix(workspace):
    sibling = workspace.with_name('workspace-other')
    sibling.mkdir()
    with pytest.raises(ValueError, match='escapes workspace'):
        ToolRegistry.resolve_in_workspace(workspace, str(sibling))


def test_read_allows_inside_symlink(workspace):
    result = build_default_registry(workspace).execute(ToolCall(
        id='safe', name='read_file', arguments={'path': 'safe-link'}))
    assert result.error is None
    assert result.result == 'inside evidence\n'
