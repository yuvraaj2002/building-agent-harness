import os
from pathlib import Path

import pytest

from harness.tools import from_workspace
from harness.tools.search_files import DEFAULT_MAX_FILE_BYTES
from harness.types import ToolCall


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


def test_truncated_source_reported_without_claiming_more_matches(tmp_path):
    (tmp_path / "a").write_bytes(b"match\n" + b"x" * DEFAULT_MAX_FILE_BYTES)
    page = search(tmp_path)
    assert len(page["matches"]) == 1
    assert page["files_truncated"] == 1
    assert page["next_offset"] is None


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


def test_skips_dependency_trees_before_entering_them(tmp_path, monkeypatch):
    ignored = tmp_path / 'node_modules'
    ignored.mkdir()
    (ignored / 'secret.txt').write_text('match ignored')
    (tmp_path / 'visible.txt').write_text('match visible')

    scandir = os.scandir

    def guarded_scandir(path):
        assert Path(path) != ignored
        return scandir(path)

    monkeypatch.setattr(os, 'scandir', guarded_scandir)
    assert [row['path'] for row in search(tmp_path)['matches']] == ['visible.txt']


def test_no_phantom_match_after_final_lf_or_in_empty_file(tmp_path):
    (tmp_path / "empty").write_text("")
    (tmp_path / "a").write_text("line\n")
    page = search(tmp_path, pattern="^$")
    assert page["matches"] == []
