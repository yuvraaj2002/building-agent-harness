from __future__ import annotations

import re
import codecs

from harness.tools.errors import ToolError
from collections.abc import Callable
from pathlib import Path

from harness.tools.workspace import resolve_in_workspace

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
        "max_matches": {
            "type": "integer",
            "minimum": 1,
            "maximum": DEFAULT_MAX_MATCHES,
            "description": f"Maximum matches to return (default {DEFAULT_MAX_MATCHES}).",
        },
    },
    "required": ["pattern"],
}


def make_search_files(workspace: Path) -> Callable[..., list[dict[str, object]]]:
    """Build a search_files tool bound to a workspace root."""

    root = workspace.resolve()

    def search_files(
        pattern: str,
        path: str = ".",
        max_matches: int = DEFAULT_MAX_MATCHES,
    ) -> list[dict[str, object]]:
        if not pattern:
            raise ValueError("pattern must be a non-empty string")
        if max_matches <= 0:
            raise ValueError("max_matches must be positive")

        try:
            regex = re.compile(pattern)
        except re.error as exc:
            raise ToolError("invalid_regex", f"invalid regex: {exc}") from exc

        start = resolve_in_workspace(root, path)
        if not start.exists():
            raise FileNotFoundError(f"path not found: {path}")

        matches: list[dict[str, object]] = []

        for file_path in _iter_text_files(root, start):
            file_matches, hit_cap = _search_file(
                root, file_path, regex, remaining=max_matches - len(matches)
            )
            matches.extend(file_matches)
            if hit_cap or len(matches) >= max_matches:
                break

        return matches

    return search_files


def _iter_text_files(root: Path, start: Path) -> list[Path]:
    if start.is_file():
        return [start]

    files: list[Path] = []
    for path in sorted(start.rglob("*"), key=lambda p: p.as_posix().lower()):
        try:
            checked = resolve_in_workspace(root, str(path))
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
    *,
    remaining: int,
) -> tuple[list[dict[str, object]], bool]:
    if remaining <= 0:
        return [], True

    try:
        # Recheck at the point of access, including discovered symlink targets.
        target = resolve_in_workspace(root, str(file_path))
        with target.open("rb") as stream:
            data = stream.read(DEFAULT_MAX_FILE_BYTES + 1)
    except (ValueError, OSError, RuntimeError):
        return [], False

    truncated = len(data) > DEFAULT_MAX_FILE_BYTES
    if truncated:
        data = data[:DEFAULT_MAX_FILE_BYTES]
    if b"\x00" in data:
        return [], False

    try:
        text = codecs.getincrementaldecoder("utf-8")().decode(data, final=not truncated)
    except UnicodeDecodeError:
        return [], False

    rel = file_path.relative_to(root).as_posix()
    found: list[dict[str, object]] = []
    for line_no, line in enumerate(text.splitlines(), start=1):
        if regex.search(line) is None:
            continue
        found.append({"path": rel, "line": line_no, "text": line.rstrip()[:240]})
        if len(found) >= remaining:
            return found, True
    return found, False
