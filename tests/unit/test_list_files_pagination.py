import pytest

from harness.tools import build_default_registry
from harness.types import ToolCall


def listing(root, **arguments):
    return build_default_registry(root).execute(ToolCall(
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
