"""Workspace-scoped, paginated text search with ripgrep."""

import os
import selectors
import shutil
import subprocess
import time
from collections.abc import Callable
from pathlib import Path

from harness.tools.tool_limits import ToolLimits
from harness.types.tool_result import ToolError
from harness.workspaces.paths import Workspace

DEFAULT_MAX_MATCHES = ToolLimits.SEARCH_MAX_MATCHES
SKIP_DIR_NAMES = (
    ".git", ".hg", ".svn", ".venv", "venv", "node_modules", "__pycache__",
    ".mypy_cache", ".pytest_cache", "dist", "build", ".tox",
)

SEARCH_FILES_PARAMETERS: dict[str, object] = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "pattern": {
            "type": "string", "minLength": 1, "maxLength": ToolLimits.SEARCH_PATTERN_CHARS,
            "description": "Ripgrep regex to search for. Set literal=true to match plain text instead.",
        },
        "path": {
            "type": "string", "minLength": 1, "maxLength": ToolLimits.PATH_CHARS,
            "description": "Workspace-relative directory or file to search. Defaults to '.'.",
        },
        "glob": {
            "type": "string", "minLength": 1, "maxLength": ToolLimits.SEARCH_GLOB_CHARS,
            "description": "Optional ripgrep path filter, for example '*.py'.",
        },
        "literal": {"type": "boolean", "description": "Match the pattern as plain text. Defaults to false."},
        "offset": {
            "type": "integer", "minimum": 0,
            "description": "Matching lines to skip (default 0). Reuse next_offset with the same query and workspace.",
        },
        "max_matches": {
            "type": "integer", "minimum": 1, "maximum": DEFAULT_MAX_MATCHES,
            "description": f"Maximum matching lines in one page (default {DEFAULT_MAX_MATCHES}).",
        },
    },
    "required": ["pattern"],
}


def make_search_files(workspace: Path) -> Callable[..., dict[str, object]]:
    paths = Workspace(workspace)

    def search_files(
        pattern: str,
        path: str = ".",
        max_matches: int = DEFAULT_MAX_MATCHES,
        offset: int = 0,
        glob: str | None = None,
        literal: bool = False,
    ) -> dict[str, object]:
        if not pattern or "\0" in pattern or (glob is not None and "\0" in glob):
            raise ToolError("invalid_arguments", "search pattern and glob must not contain NUL bytes")
        start = paths.resolve(path)
        if not start.exists():
            raise FileNotFoundError(f"path not found: {path}")
        is_file = start.is_file()
        if not is_file and not start.is_dir():
            raise ToolError("wrong_path_type", f"expected a file or directory: {path}")
        relative = start.relative_to(paths.root)
        if not is_file and any(part in SKIP_DIR_NAMES for part in relative.parts):
            return _page([])

        executable = shutil.which("rg")
        if executable is None:
            raise ToolError("dependency_missing", "ripgrep (rg) is required for search_files; install it and restart the harness")
        argv = [
            executable, "--no-config", "--sort=path", "--line-buffered", "--no-heading",
            "--line-number", "--with-filename", "--null", "--color=never", "--crlf",
            "--no-follow", "--no-binary", "--no-require-git", "--no-ignore-parent", "--no-ignore-global",
            f"--max-columns={ToolLimits.SEARCH_SNIPPET_CHARS}", "--max-columns-preview",
        ]
        if literal:
            argv.append("--fixed-strings")
        if glob is not None:
            argv.append(f"--glob={glob}")
        for name in SKIP_DIR_NAMES:
            argv.extend((f"--glob=!**/{name}", f"--glob=!**/{name}/**"))
        argv.extend((f"--regexp={pattern}", "--", f"./{relative.as_posix()}" if relative.parts else "."))
        return _search_rg(argv, paths.root, offset, max_matches, is_file=is_file)

    return search_files


def _page(matches: list[dict[str, object]], next_offset: int | None = None, reason: str | None = None) -> dict[str, object]:
    return {"matches": matches, "next_offset": next_offset, "incomplete": reason is not None, "incomplete_reason": reason}


def _search_rg(
    argv: list[str], root: Path, offset: int, limit: int, *, is_file: bool,
) -> dict[str, object]:
    matches: list[dict[str, object]] = []
    skipped = 0
    pending = bytearray()
    stderr = bytearray()
    deadline = time.monotonic() + ToolLimits.SEARCH_TIMEOUT_SECONDS
    with subprocess.Popen(argv, cwd=root, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE) as proc:
        try:
            with selectors.DefaultSelector() as selector:
                selector.register(proc.stdout, selectors.EVENT_READ, "stdout")
                selector.register(proc.stderr, selectors.EVENT_READ, "stderr")
                while selector.get_map():
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        return _page(matches, reason="timeout")
                    for key, _ in selector.select(remaining):
                        chunk = os.read(key.fileobj.fileno(), ToolLimits.SEARCH_STREAM_CHUNK_BYTES)
                        if not chunk:
                            selector.unregister(key.fileobj)
                            continue
                        if key.data == "stderr":
                            stderr.extend(chunk[:ToolLimits.SEARCH_MAX_ERROR_BYTES - len(stderr)])
                            continue
                        pending.extend(chunk)
                        while pending:
                            # The NUL boundary keeps even filenames with newlines unambiguous.
                            separator = pending.find(b"\0")
                            end = pending.find(b"\n", separator + 1) if separator >= 0 else -1
                            if end == -1:
                                if len(pending) >= ToolLimits.SEARCH_MAX_RECORD_BYTES:
                                    return _page(matches, reason="record_limit")
                                break
                            if end >= ToolLimits.SEARCH_MAX_RECORD_BYTES:
                                return _page(matches, reason="record_limit")
                            match = _parse_match(bytes(pending[:separator]), bytes(pending[separator + 1:end]))
                            del pending[:end + 1]
                            if skipped < offset:
                                skipped += 1
                            elif len(matches) == limit:
                                return _page(matches, next_offset=offset + len(matches))
                            else:
                                matches.append(match)
            code = proc.wait(timeout=max(0.001, deadline - time.monotonic()))
        except subprocess.TimeoutExpired:
            return _page(matches, reason="timeout")
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()

    if code not in (0, 1):
        detail = stderr.decode("utf-8", errors="replace").strip()
        if "regex parse error" in detail or "error parsing regex" in detail or "not allowed in a regex" in detail:
            raise ToolError("invalid_regex", f"invalid regex: {detail}")
        if matches:
            return _page(matches, reason="search_error")
        raise ToolError("command_failed", detail or "ripgrep search failed")
    # An explicitly named binary file can emit a notice rather than a match.
    if pending and not (is_file and b': binary file matches (found "\\0" byte' in pending):
        return _page(matches, reason="incomplete_record")
    return _page(matches)


def _parse_match(raw_path: bytes, record: bytes) -> dict[str, object]:
    path = Path(os.fsdecode(raw_path))
    line, colon, text = record.partition(b":")
    if path.is_absolute() or ".." in path.parts or not colon or not line.isdigit():
        raise ToolError("command_failed", "ripgrep returned an unexpected match record")
    # Avoid surrogate escapes in JSON for filenames that aren't UTF-8.
    relative = path.as_posix().encode("utf-8", errors="replace").decode("utf-8")
    snippet = text.decode("utf-8", errors="replace").rstrip()
    preview = snippet.removesuffix(" [... omitted end of long line]")
    result: dict[str, object] = {"path": relative, "line": int(line), "text": preview[:ToolLimits.SEARCH_SNIPPET_CHARS]}
    if preview != snippet or len(preview) > ToolLimits.SEARCH_SNIPPET_CHARS:
        result["snippet_truncated"] = True
    return result
