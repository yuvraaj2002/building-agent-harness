"""Bounded filename discovery without reading every file's contents."""
import fnmatch
import os
from pathlib import Path

from harness.tools.registry import ToolRegistry
from harness.types.tool_result import ToolError

GLOB_FILES_PARAMETERS = {
    "type": "object", "additionalProperties": False,
    "properties": {
        "pattern": {"type": "string", "minLength": 1, "maxLength": 512,
                    "description": "Glob matched against workspace-relative paths or basenames, e.g. *.py or src/**/*.tsx."},
        "path": {"type": "string", "minLength": 1, "maxLength": 4096},
        "offset": {"type": "integer", "minimum": 0},
        "limit": {"type": "integer", "minimum": 1, "maximum": 200},
    }, "required": ["pattern"],
}
# Skip generated/dependency trees, not arbitrary hidden project files.
IGNORED = {".git", "node_modules", ".venv", "venv", "__pycache__", "dist", "build"}
MAX_SCANNED = 20_000


def make_glob_files(workspace: Path):
    root = workspace.resolve()

    def glob_files(pattern: str, path: str = ".", offset: int = 0, limit: int = 100):
        target = ToolRegistry.resolve_in_workspace(root, path)
        if not target.is_dir():
            raise NotADirectoryError(path)
        matches = []
        scanned = 0
        scan_limited = False

        def walk_error(error):
            raise error

        for directory, dirs, files in os.walk(target, followlinks=False, onerror=walk_error):
            dirs[:] = sorted(d for d in dirs if d not in IGNORED and not (Path(directory) / d).is_symlink())
            for name in sorted(files):
                scanned += 1
                if scanned > MAX_SCANNED:
                    scan_limited = True
                    break
                candidate = Path(directory) / name
                if candidate.is_symlink():
                    continue
                rel = candidate.relative_to(root).as_posix()
                if fnmatch.fnmatchcase(rel, pattern) or fnmatch.fnmatchcase(name, pattern):
                    matches.append(rel)
            if scan_limited:
                break
        page = matches[offset:offset + limit]
        return {
            "paths": page,
            "next_offset": offset + len(page) if offset + limit < len(matches) else None,
            "scan_limited": scan_limited,
            "scanned_files": min(scanned, MAX_SCANNED),
            "skipped_directories": sorted(IGNORED),
        }

    return glob_files
