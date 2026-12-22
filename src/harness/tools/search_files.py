from __future__ import annotations

import codecs
import os
import re
from collections.abc import Callable, Iterator
from pathlib import Path

from harness.tools.tool_limits import ToolLimits
from harness.types.tool_result import ToolError
from harness.workspaces.paths import Workspace

DEFAULT_MAX_MATCHES = ToolLimits.SEARCH_MAX_MATCHES
DEFAULT_MAX_FILE_BYTES = ToolLimits.SEARCH_MAX_FILE_BYTES
SKIP_DIR_NAMES = {
    ".git",
    ".hg",
    ".svn",
    ".venv",
    "venv",
    "node_modules",
    "__pycache__",
    ".mypy_cache",
    ".pytest_cache",
    "dist",
    "build",
    ".tox",
}

SEARCH_FILES_PARAMETERS: dict[str, object] = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "pattern": {
            "type": "string",
            "minLength": 1,
            "maxLength": ToolLimits.SEARCH_PATTERN_CHARS,
            "description": "Python regex to search for inside text files.",
        },
        "path": {
            "type": "string",
            "minLength": 1,
            "maxLength": ToolLimits.PATH_CHARS,
            "description": "Workspace-relative directory or file to search under. Defaults to '.'.",
        },
        "offset": {
            "type": "integer",
            "minimum": 0,
            "description": "Matching lines to skip (default 0). Use next_offset with unchanged arguments and workspace.",
        },
        "max_matches": {
            "type": "integer",
            "minimum": 1,
            "maximum": DEFAULT_MAX_MATCHES,
            "description": f"Maximum matches to return (default {DEFAULT_MAX_MATCHES}).",
        },
    },
    "required": ["pattern"],
}


def make_search_files(workspace: Path) -> Callable[..., dict[str, object]]:
    """Build a search_files tool bound to a workspace root."""

    paths = Workspace(workspace)

    def search_files(
        pattern: str,
        path: str = ".",
        max_matches: int = DEFAULT_MAX_MATCHES,
        offset: int = 0,
    ) -> dict[str, object]:
        if not pattern:
            raise ValueError("pattern must be a non-empty string")
        if offset < 0:
            raise ValueError("offset must be nonnegative")
        if max_matches <= 0:
            raise ValueError("max_matches must be positive")

        try:
            regex = re.compile(pattern)
        except re.error as exc:
            raise ToolError("invalid_regex", f"invalid regex: {exc}") from exc

        start = paths.resolve(path)
        if not start.exists():
            raise FileNotFoundError(f"path not found: {path}")

        matches: list[dict[str, object]] = []
        skipped = 0
        truncated_files = 0
        for file_path in _iter_text_files(paths, start):
            file_matches, file_truncated = _search_file(paths, file_path, regex)
            truncated_files += int(file_truncated)
            for match in file_matches:
                if skipped < offset:
                    skipped += 1
                    continue
                if len(matches) == max_matches:
                    return {
                        "matches": matches,
                        "next_offset": offset + len(matches),
                        "files_truncated": truncated_files,
                    }
                matches.append(match)

        return {"matches": matches, "next_offset": None,
                "files_truncated": truncated_files}

    return search_files


def _iter_text_files(paths: Workspace, start: Path) -> Iterator[Path]:
    if start.is_file():
        yield start
        return
    if any(part in SKIP_DIR_NAMES for part in start.relative_to(paths.root).parts):
        return

    # Sort one directory at a time and prune ignored trees before descending.
    def order(name: str) -> tuple[str, str]:
        return name.casefold(), name

    for directory, dirs, files in os.walk(start, followlinks=False):
        dirs[:] = sorted((name for name in dirs if name not in SKIP_DIR_NAMES), key=order)
        for name in sorted(files, key=order):
            if name not in SKIP_DIR_NAMES:
                yield Path(directory) / name


def _search_file(
    paths: Workspace,
    file_path: Path,
    regex: re.Pattern[str],
) -> tuple[Iterator[dict[str, object]], bool]:
    try:
        # Recheck at the point of access, including discovered symlink targets.
        target = paths.resolve(str(file_path))
        if not target.is_file():
            return iter(()), False
        with target.open("rb") as stream:
            data = stream.read(DEFAULT_MAX_FILE_BYTES + 1)
    except (ValueError, OSError, RuntimeError):
        return iter(()), False

    truncated = len(data) > DEFAULT_MAX_FILE_BYTES
    if truncated:
        data = data[:DEFAULT_MAX_FILE_BYTES]
    if b"\x00" in data:
        return iter(()), truncated

    try:
        text = codecs.getincrementaldecoder("utf-8")().decode(data, final=not truncated)
    except UnicodeDecodeError:
        return iter(()), truncated

    rel = file_path.relative_to(paths.root).as_posix()

    def matches() -> Iterator[dict[str, object]]:
        # Match read_file line numbering: only LF ends a line (including CRLF).
        lines = text.split("\n")
        if lines[-1] == "":
            lines.pop()
        for line_no, line in enumerate(lines, start=1):
            line = line.removesuffix("\r")
            if regex.search(line) is not None:
                yield {"path": rel, "line": line_no, "text": line.rstrip()[:ToolLimits.SEARCH_SNIPPET_CHARS]}

    return matches(), truncated
