from pathlib import Path

import pytest

from harness.tools import from_workspace
from harness.types import ToolCall


def read(tmp_path, **arguments):
    return from_workspace(tmp_path).execute(ToolCall(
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
