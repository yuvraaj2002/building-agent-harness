from pathlib import Path


def resolve_in_workspace(workspace: Path, relative_path: str) -> Path:
    """Resolve a path under workspace; reject escapes and missing parents via resolve()."""
    root = workspace.resolve()
    candidate = (root / relative_path).resolve()
    try:
        candidate.relative_to(root)
    except ValueError as exc:
        raise ValueError(f"path escapes workspace: {relative_path}") from exc
    return candidate
