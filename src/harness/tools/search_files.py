from __future__ import annotations

import codecs
import re
from collections.abc import Callable, Iterator
from pathlib import Path

from harness.tools.registry import ToolRegistry
from harness.types.tool_result import ToolError

DEFAULT_MAX_MATCHES = 50
DEFAULT_MAX_FILE_BYTES = 50_000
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
            "maxLength": 4096,
            "description": "Python regex to search for inside text files.",
        },
        "path": {
            "type": "string",
            "minLength": 1,
            "maxLength": 4096,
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

    root = workspace.resolve()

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

        start = ToolRegistry.resolve_in_workspace(root, path)
        if not start.exists():
            raise FileNotFoundError(f"path not found: {path}")

        matches: list[dict[str, object]] = []
        skipped = 0
        truncated_files = 0
        for file_path in _iter_text_files(root, start):
            file_matches, file_truncated = _search_file(root, file_path, regex)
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


def _iter_text_files(root: Path, start: Path) -> list[Path]:
    if start.is_file():
        return [start]

    files: list[Path] = []
    for path in sorted(start.rglob("*"), key=lambda p: (p.as_posix().casefold(), p.as_posix())):
        try:
            checked = ToolRegistry.resolve_in_workspace(root, str(path))
        except (ValueError, OSError, RuntimeError):
            # Discovered links outside the workspace are not search candidates.
            continue
        if not checked.is_file():
            continue
        if any(part in SKIP_DIR_NAMES for part in path.relative_to(root).parts):
            continue
        files.append(path)
    return files


def _search_file(
    root: Path,
    file_path: Path,
    regex: re.Pattern[str],
) -> tuple[Iterator[dict[str, object]], bool]:
    try:
        # Recheck at the point of access, including discovered symlink targets.
        target = ToolRegistry.resolve_in_workspace(root, str(file_path))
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

    rel = file_path.relative_to(root).as_posix()

    def matches() -> Iterator[dict[str, object]]:
        # Match read_file line numbering: only LF ends a line (including CRLF).
        lines = text.split("\n")
        if lines[-1] == "":
            lines.pop()
        for line_no, line in enumerate(lines, start=1):
            line = line.removesuffix("\r")
            if regex.search(line) is not None:
                yield {"path": rel, "line": line_no, "text": line.rstrip()[:240]}

    return matches(), truncated
