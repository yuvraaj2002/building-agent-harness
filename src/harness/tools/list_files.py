from collections.abc import Callable
from pathlib import Path

from harness.tools.workspace import resolve_in_workspace


LIST_FILES_PARAMETERS: dict[str, object] = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "path": {
            "type": "string",
            "minLength": 1,
            "maxLength": 4096,
            "description": "Directory relative to the workspace root. Defaults to '.'.",
        },
    },
    "required": [],
}


def make_list_files(workspace: Path) -> Callable[..., list[str]]:
    """Build a list_files tool bound to a workspace root."""

    root = workspace.resolve()

    def list_files(path: str = ".") -> list[str]:
        target = resolve_in_workspace(root, path)
        if not target.exists():
            raise FileNotFoundError(f"directory not found: {path}")
        if not target.is_dir():
            raise NotADirectoryError(f"not a directory: {path}")

        names: list[str] = []
        for entry in sorted(target.iterdir(), key=lambda p: p.name.lower()):
            try:
                checked = resolve_in_workspace(root, str(entry))
            except (ValueError, OSError, RuntimeError):
                continue
            rel = entry.relative_to(root).as_posix()
            if checked.is_dir():
                names.append(f"{rel}/")
            else:
                names.append(rel)
        return names

    return list_files
