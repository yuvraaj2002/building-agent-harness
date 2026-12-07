from pathlib import Path

from harness.tools.errors import ToolError


def resolve_in_workspace(workspace: Path, relative_path: str) -> Path:
    """Resolve traversal and symlinks, then require containment under workspace.

    Missing paths are left for the caller to report. This is application-level
    validation, not protection against concurrent filesystem replacement.
    """
    root = workspace.resolve()
    candidate = (root / relative_path).resolve()
    try:
        candidate.relative_to(root)
    except ValueError as exc:
        raise ToolError("path_outside_workspace", f"path escapes workspace: {relative_path}") from exc
    return candidate
