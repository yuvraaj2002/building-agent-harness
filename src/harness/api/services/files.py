"""Read, search, and validate paths in a session workspace."""

from pathlib import Path

from fastapi import HTTPException

from harness.api.store import SessionStore
from harness.tools.list_files import make_list_files
from harness.tools.read_file import make_read_file
from harness.tools.registry import ToolRegistry
from harness.types.tool_result import ToolError
from harness.workspaces.path_search import WorkspacePathSearch

_IMAGE_MEDIA_TYPES = {
    ".avif": "image/avif",
    ".bmp": "image/bmp",
    ".gif": "image/gif",
    ".ico": "image/x-icon",
    ".jpeg": "image/jpeg",
    ".jpg": "image/jpeg",
    ".png": "image/png",
    ".svg": "image/svg+xml",
    ".webp": "image/webp",
}
MAX_IMAGE_PREVIEW_BYTES = 25 * 1024 * 1024


def _workspace_root(session_id: str, store: SessionStore) -> Path:
    session = store.get(session_id)
    if session is None:
        raise HTTPException(404, "session not found")
    if not session.workspace:
        raise HTTPException(404, "session has no workspace")
    return Path(session.workspace).resolve()


def read_workspace_files(session_id: str, store: SessionStore, path: str, offset: int, preview: bool) -> dict:
    root = _workspace_root(session_id, store)
    try:
        if preview:
            return {"content": make_read_file(root)(path)}
        return make_list_files(root)(path, offset=offset)
    except FileNotFoundError as exc:
        raise HTTPException(404, str(exc)) from exc
    except (ToolError, ValueError, UnicodeError, OSError) as exc:
        raise HTTPException(422, str(exc)) from exc


def resolve_workspace_image(session_id: str, store: SessionStore, path: str) -> tuple[Path, str]:
    root = _workspace_root(session_id, store)
    try:
        target = ToolRegistry.resolve_in_workspace(root, path)
    except (ToolError, ValueError, OSError) as exc:
        raise HTTPException(422, str(exc)) from exc
    media_type = _IMAGE_MEDIA_TYPES.get(target.suffix.lower())
    if media_type is None:
        raise HTTPException(415, "Unsupported image type.")
    if not target.exists():
        raise HTTPException(404, f"file not found: {path}")
    if not target.is_file():
        raise HTTPException(422, f"not a file: {path}")
    if target.stat().st_size > MAX_IMAGE_PREVIEW_BYTES:
        raise HTTPException(413, "Image is too large to preview.")
    return target, media_type


def find_workspace_paths(
    session_id: str,
    store: SessionStore,
    path_search: WorkspacePathSearch,
    query: str,
    limit: int,
    include_directories: bool,
) -> list[str]:
    root = _workspace_root(session_id, store)
    # A partial name like "[slug" is a literal path query, rather than a glob.
    needle = query.strip().casefold().replace("[", r"\[")
    if not needle:
        return []
    try:
        return path_search.search(root, needle, limit, include_directories)
    except (OSError, RuntimeError, ValueError) as exc:
        raise HTTPException(503, f"Workspace search unavailable. {exc}") from exc


class WorkspaceFileService:
    """Class-based facade for workspace file operations."""

    def read(self, session_id: str, store: SessionStore, path: str, offset: int, preview: bool) -> dict:
        return read_workspace_files(session_id, store, path, offset, preview)

    def resolve_image(self, session_id: str, store: SessionStore, path: str) -> tuple[Path, str]:
        return resolve_workspace_image(session_id, store, path)

    def search(self, session_id: str, store: SessionStore, path_search: WorkspacePathSearch, query: str, limit: int, include_directories: bool) -> list[str]:
        return find_workspace_paths(session_id, store, path_search, query, limit, include_directories)
