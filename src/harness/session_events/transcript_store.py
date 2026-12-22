"""Locate session event logs in application-owned storage outside workspaces."""

from __future__ import annotations

import errno
import hashlib
import json
import os
import re
import stat
import sys
from datetime import datetime, timezone
from pathlib import Path
from shutil import rmtree
from tempfile import NamedTemporaryFile

from harness.session_events.transcript_file import Transcript


_SESSION_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,127}")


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
    workspaces = data_root / "workspaces"
    directory = workspaces / _workspace_key(root)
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

    def workspace_transcripts(self, workspace_root: str | Path) -> dict[str, Transcript]:
        """Find session transcripts for a workspace, even if its folder moved or disappeared."""
        sessions = self._sessions_directory(workspace_root)
        transcripts = {}
        for path in sessions.glob("*/events.jsonl"):
            session_id = path.parent.name
            if path.is_file() and _SESSION_ID.fullmatch(session_id):
                transcripts[session_id] = Transcript(path)
        return transcripts

    def delete_workspace(self, workspace_root: str | Path) -> None:
        """Remove history and transcript metadata, not shared workspace settings."""
        sessions = self._sessions_directory(workspace_root)
        try:
            rmtree(sessions)
        except FileNotFoundError:
            pass

        directory = sessions.parent
        (directory / "workspace.json").unlink(missing_ok=True)
        try:
            directory.rmdir()
        except FileNotFoundError:
            pass
        except OSError as exc:
            # Only remove an empty namespace. Settings or their in-progress
            # temporary file can appear at any point during history deletion.
            if exc.errno not in (errno.ENOTEMPTY, errno.EEXIST):
                raise
