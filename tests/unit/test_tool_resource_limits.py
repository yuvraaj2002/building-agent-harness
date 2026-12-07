import subprocess
import sys
from pathlib import Path

import pytest

from harness.tools import build_default_registry
from harness.tools.process import capture_bounded
from harness.types import ToolCall


@pytest.mark.parametrize(('name', 'arguments', 'code'), [
    ('missing_tool', {}, 'unknown_tool'),
    ('read_file', {'path': 4}, 'invalid_arguments'),
    ('read_file', {'path': '../escape'}, 'path_outside_workspace'),
    ('read_file', {'path': 'missing'}, 'not_found'),
    ('read_file', {'path': '.'}, 'wrong_path_type'),
    ('search_files', {'pattern': '['}, 'invalid_regex'),
    ('read_file', {'path': 'binary'}, 'binary_file'),
    ('read_file', {'path': 'invalid'}, 'invalid_encoding'),
])
def test_error_codes(tmp_path, name, arguments, code):
    (tmp_path / 'binary').write_bytes(b'\x00')
    (tmp_path / 'invalid').write_bytes(b'\xff')
    result = build_default_registry(tmp_path).execute(ToolCall(id='x', name=name, arguments=arguments))
    assert result.error_code == code
    assert result.error


def test_file_reads_are_bounded(tmp_path, monkeypatch):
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
    registry = build_default_registry(tmp_path)
    read = registry.execute(ToolCall(id='r', name='read_file', arguments={'path': 'large', 'max_bytes': 20}))
    search = registry.execute(ToolCall(id='s', name='search_files', arguments={'pattern': 'a'}))
    assert read.error is None and 'truncated' in read.result
    assert search.error is None and search.result["matches"]
    assert reads == [21, 50_001]


def test_truncation_does_not_break_utf8(tmp_path):
    (tmp_path / 'text').write_text('a€z')
    result = build_default_registry(tmp_path).execute(ToolCall(
        id='r', name='read_file', arguments={'path': 'text', 'max_bytes': 2}))
    assert result.error is None
    assert result.result.startswith('a\n')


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
