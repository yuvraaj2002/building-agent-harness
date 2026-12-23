"""Locate session event logs in application-owned storage outside workspaces."""

from __future__ import annotations

import errno
import hashlib
import json
import os
import re
import stat
import sys
from collections.abc import Iterator
from contextlib import ExitStack, contextmanager
from datetime import datetime, timezone
from pathlib import Path
from shutil import rmtree
from tempfile import NamedTemporaryFile

from harness.session_events.transcript_file import Transcript


_SESSION_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,127}")
_WORKSPACE_ID = re.compile(r"[0-9a-f]{64}")


def application_data_dir() -> Path:
    """Resolve application data without creating directories."""
    override = os.environ.get("HARNESS_DATA_DIR")
    if override:
        return application_storage_root(override)
    if sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support"
        return _prefer_existing_data_dir(base / "harness", base / "Harness")
    if sys.platform == "win32":
        app_data = Path.home() / "AppData"
        roaming = Path(os.environ.get("APPDATA") or app_data / "Roaming")
        local = Path(os.environ.get("LOCALAPPDATA") or app_data / "Local")
        return _prefer_existing_data_dir(roaming / "harness", local / "Harness")
    base = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share"))
    if not base.is_absolute():
        base = Path.home() / ".local" / "share"
    return base / "harness"


def _prefer_existing_data_dir(default: Path, previous: Path) -> Path:
    """Keep using an existing installation rather than silently hiding its sessions."""
    return previous if not default.exists() and previous.is_dir() else default


def workspace_id(workspace_root: str | Path) -> str:
    """Path identity, not Git identity: moving a workspace changes its ID."""
    canonical = Path(workspace_root).expanduser().resolve(strict=True)
    return _workspace_key(canonical)


def application_storage_root(path: str | Path) -> Path:
    """Canonicalize trusted OS/configured ancestors, not the app directory itself."""
    root = Path(path).expanduser()
    if not root.name or root.name == "..":
        return root.resolve()
    return root.parent.resolve() / root.name


def check_storage_directory(path: Path) -> None:
    """Reject unsafe app-owned directory entries; an absent directory is allowed."""
    try:
        mode = path.lstat().st_mode
    except FileNotFoundError:
        return
    if not stat.S_ISDIR(mode) or path.is_junction():
        raise ValueError(f"Unsafe app-data directory: {path} (expected a directory, not a link)")


def workspace_storage_directory(
    data_root: Path, workspace_root: str | Path, *, require_directory: bool = False,
) -> Path:
    """Locate a canonical workspace's shared app-data namespace without creating it."""
    root = Path(workspace_root).expanduser().resolve(strict=require_directory)
    if require_directory and not root.is_dir():
        raise ValueError("workspace_root must be a directory")
    if data_root.is_relative_to(root):
        raise ValueError("app-data directory must be outside the workspace")
    return workspace_storage_directory_by_id(data_root, _workspace_key(root))


def workspace_storage_directory_by_id(data_root: Path, workspace_id: str) -> Path:
    """Validate an app-owned namespace without resolving or accessing the project."""
    if not _WORKSPACE_ID.fullmatch(workspace_id):
        raise ValueError("Invalid workspace ID")
    workspaces = data_root / "workspaces"
    directory = workspaces / workspace_id
    for component in (data_root, workspaces, directory):
        check_storage_directory(component)
    return directory


def _workspace_key(canonical: Path) -> str:
    return hashlib.sha256(os.fsencode(canonical)).hexdigest()


class TranscriptStore:
    def __init__(self, data_root: str | Path | None = None) -> None:
        self.data_root = application_storage_root(
            application_data_dir() if data_root is None else data_root,
        )

    def session_path(self, *, workspace_root: str | Path | None, session_id: str) -> Path:
        """Resolve a transcript location without creating files or requiring a live repo."""
        if not _SESSION_ID.fullmatch(session_id):
            raise ValueError("session_id must be a safe identifier of at most 128 characters")
        return self._sessions_directory(workspace_root) / session_id / "events.jsonl"

    def _sessions_directory(self, workspace_root: str | Path | None) -> Path:
        """Choose the storage namespace without requiring the workspace to exist."""
        if workspace_root is None:
            return self.data_root / "unbound" / "sessions"

        sessions = workspace_storage_directory(self.data_root, workspace_root) / "sessions"
        check_storage_directory(sessions)
        return sessions

    def open_session(self, *, workspace_root: str | Path | None, session_id: str) -> Transcript:
        """Create or reopen a transcript. None selects the unbound-session namespace."""
        path = self.session_path(workspace_root=workspace_root, session_id=session_id)
        if workspace_root is not None:
            workspace = Path(workspace_root).expanduser().resolve(strict=True)
            if not workspace.is_dir():
                raise ValueError("workspace_root must be a directory")
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        if workspace_root is not None:
            self._write_workspace_metadata(path.parents[2], workspace)
        descriptor = os.open(path, os.O_CREAT | os.O_APPEND | os.O_WRONLY, 0o600)
        os.close(descriptor)
        return Transcript(path)

    @staticmethod
    def _write_workspace_metadata(directory: Path, workspace: Path) -> None:
        metadata = directory / "workspace.json"
        if metadata.exists():
            return
        stream = NamedTemporaryFile(dir=directory, prefix=".workspace-", delete=False)
        temporary = Path(stream.name)
        try:
            with stream:
                content = json.dumps({"path": str(workspace), "created_at": datetime.now(timezone.utc).isoformat()}, indent=2) + "\n"
                stream.write(content.encode("utf-8"))
            temporary.replace(metadata)
        finally:
            temporary.unlink(missing_ok=True)

    def find_session(self, session_id: str) -> Transcript | None:
        """Find one session regardless of its workspace namespace."""
        try:
            unbound = self.session_path(workspace_root=None, session_id=session_id)
        except ValueError:
            return None
        bound = self.data_root.glob(f"workspaces/*/sessions/{session_id}/events.jsonl")
        paths = [path for path in (unbound, *bound) if path.is_file()]
        if len(paths) > 1:
            raise ValueError(f"Multiple transcripts for session {session_id}")
        if not paths:
            return None
        return Transcript(paths[0])

    def read_metadata(self, transcript: Transcript) -> dict | None:
        """Read lightweight session metadata without following app-data links."""
        target = transcript.path.parent / "meta.json"
        try:
            check_storage_directory(target.parent)
            mode = target.lstat().st_mode
            if not stat.S_ISREG(mode):
                return None
            fd = os.open(target, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
            with os.fdopen(fd, encoding="utf-8") as stream:
                if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
                    return None
                raw = stream.read(65537)
            if len(raw) > 65536:
                return None
            value = json.loads(raw)
            return value if isinstance(value, dict) else None
        except (OSError, ValueError, json.JSONDecodeError):
            return None

    def write_metadata(self, transcript: Transcript, value: dict) -> None:
        """Atomically replace metadata for one existing session."""
        target = transcript.path.parent / "meta.json"
        check_storage_directory(target.parent)
        try:
            with NamedTemporaryFile(mode="w", encoding="utf-8", dir=target.parent,
                                    prefix=".meta-", delete=False) as stream:
                temporary = Path(stream.name)
                json.dump(value, stream, indent=2)
                stream.write("\n")
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, target)
        finally:
            if "temporary" in locals():
                temporary.unlink(missing_ok=True)

    def workspace_transcripts(self, workspace_root: str | Path) -> dict[str, Transcript]:
        """Find session transcripts for a workspace, even if its folder moved or disappeared."""
        sessions = self._sessions_directory(workspace_root)
        transcripts = {}
        for path in sessions.glob("*/events.jsonl"):
            session_id = path.parent.name
            if path.is_file() and _SESSION_ID.fullmatch(session_id):
                transcripts[session_id] = Transcript(path)
        return transcripts

    @contextmanager
    def _open_workspace_directory(self, workspace_id: str) -> Iterator[tuple[int, int]]:
        """Pin validated app-owned ancestors; never follow a substituted symlink."""
        directory = workspace_storage_directory_by_id(self.data_root, workspace_id)
        flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
        with ExitStack() as stack:
            parent_fd = None
            for component in (self.data_root, "workspaces", workspace_id):
                try:
                    fd = os.open(component, flags, dir_fd=parent_fd)
                except OSError as exc:
                    if exc.errno in (errno.ELOOP, errno.ENOTDIR):
                        raise ValueError(f"Unsafe app-data directory: {directory}") from exc
                    raise
                stack.callback(os.close, fd)
                if component == "workspaces":
                    workspaces_fd = fd
                parent_fd = fd
            yield workspaces_fd, fd

    def workspace_session_ids(self, workspace_id: str) -> list[str]:
        """List session namespaces by ID, without reading or following their contents."""
        with self._open_workspace_directory(workspace_id) as (_, directory_fd):
            try:
                sessions_fd = os.open(
                    "sessions", os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW,
                    dir_fd=directory_fd,
                )
            except FileNotFoundError:
                return []
            except OSError as exc:
                if exc.errno in (errno.ELOOP, errno.ENOTDIR):
                    raise ValueError("Unsafe app-data directory: sessions") from exc
                raise
            try:
                with os.scandir(sessions_fd) as entries:
                    # Include IDs even if a damaged/partial session has no event log,
                    # so it cannot bypass the repository's active-run preflight.
                    return sorted(entry.name for entry in entries if _SESSION_ID.fullmatch(entry.name))
            finally:
                os.close(sessions_fd)

    def delete_workspace(self, workspace_id: str) -> None:
        """Remove the entire app-owned namespace, never the actual project directory."""
        if not rmtree.avoids_symlink_attacks:
            raise OSError("Safe workspace deletion is not supported on this platform")
        with self._open_workspace_directory(workspace_id) as (workspaces_fd, _):
            rmtree(workspace_id, dir_fd=workspaces_fd)
