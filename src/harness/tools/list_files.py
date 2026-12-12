from collections.abc import Callable
from pathlib import Path

from harness.tools.registry import ToolRegistry


DEFAULT_LIMIT = 100

LIST_FILES_PARAMETERS: dict[str, object] = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "offset": {
            "type": "integer", "minimum": 0,
            "description": "Eligible entries to skip (default 0). Use next_offset for the next page.",
        },
        "limit": {
            "type": "integer", "minimum": 1, "maximum": DEFAULT_LIMIT,
            "description": "Maximum entries per page (default and maximum 100).",
        },
        "path": {
            "type": "string",
            "minLength": 1,
            "maxLength": 4096,
            "description": "Directory relative to the workspace root. Defaults to '.'.",
        },
    },
    "required": [],
}


def make_list_files(workspace: Path) -> Callable[..., dict[str, object]]:
    """Build a list_files tool bound to a workspace root."""

    root = workspace.resolve()

    def list_files(path: str = ".", offset: int = 0, limit: int = DEFAULT_LIMIT) -> dict[str, object]:
        target = ToolRegistry.resolve_in_workspace(root, path)
        if not target.exists():
            raise FileNotFoundError(f"directory not found: {path}")
        if not target.is_dir():
            raise NotADirectoryError(f"not a directory: {path}")

        names: list[str] = []
        skipped = 0
        for entry in sorted(target.iterdir(), key=lambda p: (p.name.casefold(), p.name)):
            try:
                checked = ToolRegistry.resolve_in_workspace(root, str(entry))
            except (ValueError, OSError, RuntimeError):
                continue
            if skipped < offset:
                skipped += 1
                continue
            if len(names) == limit:
                return {"entries": names, "next_offset": offset + len(names)}
            rel = entry.relative_to(root).as_posix()
            if checked.is_dir():
                names.append(f"{rel}/")
            else:
                names.append(rel)
        return {"entries": names, "next_offset": None}

    return list_files
