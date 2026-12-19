"""Read, search, and validate paths in a session workspace."""

from pathlib import Path

from fastapi import HTTPException

from harness.api.store import SessionRepository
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


class WorkspaceFileService:
    """Read and search files in a session's workspace."""

    @staticmethod
    def workspace_root(session_id: str, store: SessionRepository) -> Path:
        session = store.get(session_id)
        if session is None:
            raise HTTPException(404, "session not found")
        if not session.workspace:
            raise HTTPException(404, "session has no workspace")
        return Path(session.workspace).resolve()

    def read(self, session_id: str, store: SessionRepository, path: str, offset: int) -> dict:
        root = self.workspace_root(session_id, store)
        try:
            start = ToolRegistry.resolve_in_workspace(root, path)
            if not start.exists():
                raise FileNotFoundError(f"directory not found: {path}")
            if not start.is_dir():
                raise NotADirectoryError(f"not a directory: {path}")
            files = []
            for candidate in sorted(start.rglob("*"), key=lambda item: item.relative_to(root).as_posix().casefold()):
                try:
                    target = ToolRegistry.resolve_in_workspace(root, str(candidate))
                except (ToolError, ValueError, OSError):
                    continue
                if target.is_file():
                    files.append(target.relative_to(root).as_posix())
            page = files[offset:offset + 100]
            return {"entries": page, "next_offset": offset + len(page) if offset + len(page) < len(files) else None}
        except FileNotFoundError as exc:
            raise HTTPException(404, str(exc)) from exc
        except (ToolError, ValueError, UnicodeError, OSError) as exc:
            raise HTTPException(422, str(exc)) from exc

    def content(self, session_id: str, store: SessionRepository, path: str) -> dict:
        root = self.workspace_root(session_id, store)
        try:
            return {"content": make_read_file(root)(path)}
        except FileNotFoundError as exc:
            raise HTTPException(404, str(exc)) from exc
        except (ToolError, ValueError, UnicodeError, OSError) as exc:
            raise HTTPException(422, str(exc)) from exc

    def resolve_image(self, session_id: str, store: SessionRepository, path: str) -> tuple[Path, str]:
        root = self.workspace_root(session_id, store)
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

    def search(
        self,
        session_id: str,
        store: SessionRepository,
        path_search: WorkspacePathSearch,
        query: str,
        limit: int,
        include_directories: bool,
    ) -> list[str]:
        root = self.workspace_root(session_id, store)
        # A partial name like "[slug" is a literal path query, rather than a glob.
        needle = query.strip().casefold().replace("[", r"\[")
        if not needle:
            return []
        try:
            return path_search.search(root, needle, limit, include_directories)
        except (OSError, RuntimeError, ValueError) as exc:
            raise HTTPException(503, f"Workspace search unavailable. {exc}") from exc
