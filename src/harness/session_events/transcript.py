"""Store session event transcripts in application-owned storage outside workspaces.

Layout: <data_root>/workspaces/<workspace_hash>/sessions/<session_id>/transcript.jsonl
The workspace hash is SHA-256 of its resolved absolute path (including symlink
resolution), so moving a workspace changes its identity; changing its code does
not. Sessions without a workspace use <data_root>/unbound/sessions/<session_id>/.
HARNESS_DATA_DIR can override the platform's default application data directory.

Each JSONL line is one complete JSON event followed by a newline. Callers choose
which events to record, such as user/assistant messages, tool calls/results and
errors; this module only stores them. Reads and appends use file locks, appends
are flushed to disk, and incomplete final lines are rejected rather than silently
repaired or discarded. Explicit resets atomically replace the transcript.
"""

from __future__ import annotations

import errno
import hashlib
import os
import re
import sys
from contextlib import contextmanager
from collections.abc import Iterator
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import BinaryIO

from harness.session_events.events import SessionEvent

# Compatibility name for callers and existing JSONL records.
TranscriptEvent = SessionEvent
_SESSION_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,127}")


def application_data_dir() -> Path:
    """Resolve application data without creating directories."""
    override = os.environ.get("HARNESS_DATA_DIR")
    if override:
        return Path(override).expanduser().resolve()
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "Harness"
    if sys.platform == "win32":
        return Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local")) / "Harness"
    base = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share"))
    if not base.is_absolute():
        base = Path.home() / ".local" / "share"
    return base / "harness"


def workspace_id(workspace_root: str | Path) -> str:
    """Path identity, not Git identity: moving a workspace changes its ID."""
    canonical = str(Path(workspace_root).expanduser().resolve(strict=True))
    return hashlib.sha256(os.fsencode(canonical)).hexdigest()


class Transcript:
    """Append complete JSONL events; Unix file locking coordinates writers.

    An incomplete final line blocks appends rather than silently losing evidence.
    Only explicit clear/reset operations discard history.
    """

    def __init__(self, path: Path) -> None:
        self.path = path

    @contextmanager
    def _locked_stream(self, *, writing: bool) -> Iterator[BinaryIO]:
        # The local harness targets macOS/Linux; fail explicitly elsewhere.
        import fcntl

        mode = "r+b" if writing else "rb"
        lock = fcntl.LOCK_EX if writing else fcntl.LOCK_SH
        with self.path.open(mode) as stream:
            fcntl.flock(stream.fileno(), lock)
            try:
                yield stream
            finally:
                fcntl.flock(stream.fileno(), fcntl.LOCK_UN)

    def _validate_tail(self, content: bytes) -> None:
        if content and not content.endswith(b"\n"):
            raise ValueError(f"Incomplete transcript tail requires recovery: {self.path}")

    def append(self, event: TranscriptEvent) -> None:
        """Durably append one event, rejecting an incomplete existing tail."""
        encoded = (event.model_dump_json() + "\n").encode("utf-8")
        with self._locked_stream(writing=True) as stream:
            stream.seek(0, os.SEEK_END)
            if stream.tell():
                stream.seek(-1, os.SEEK_END)
                self._validate_tail(stream.read(1))
            stream.seek(0, os.SEEK_END)
            stream.write(encoded)
            stream.flush()
            os.fsync(stream.fileno())

    def clear(self) -> None:
        """Explicitly clear all events under the transcript's exclusive lock."""
        with self._locked_stream(writing=True) as stream:
            stream.seek(0)
            stream.truncate(0)
            stream.flush()
            os.fsync(stream.fileno())

    def reset(self, header: TranscriptEvent) -> None:
        """Replace history atomically with a fresh session header."""
        stream = NamedTemporaryFile(
            dir=self.path.parent, prefix=".transcript-", delete=False,
        )
        temporary = Path(stream.name)
        try:
            with stream:
                stream.write((header.model_dump_json() + "\n").encode("utf-8"))
                stream.flush()
                os.fsync(stream.fileno())
            temporary.replace(self.path)
        finally:
            temporary.unlink(missing_ok=True)

    def read_events(self) -> list[TranscriptEvent]:
        """Read complete events under a shared lock; never repair partial data."""
        with self._locked_stream(writing=False) as stream:
            content = stream.read()
        self._validate_tail(content)
        return [TranscriptEvent.model_validate_json(line) for line in content.splitlines()]

    def delete(self) -> None:
        """Remove the transcript and its session directory if empty."""
        self.path.unlink()
        try:
            self.path.parent.rmdir()
        except OSError as exc:
            if exc.errno not in (errno.ENOTEMPTY, errno.EEXIST, errno.ENOENT):
                raise


class TranscriptStore:
    def __init__(self, data_root: str | Path | None = None) -> None:
        if data_root is None:
            self.data_root = application_data_dir()
        else:
            self.data_root = Path(data_root).expanduser().resolve()

    def session_path(self, *, workspace_root: str | Path | None, session_id: str) -> Path:
        """Resolve a transcript location without creating files or requiring a live repo."""
        if not _SESSION_ID.fullmatch(session_id):
            raise ValueError("session_id must be a safe identifier of at most 128 characters")
        return self._sessions_directory(workspace_root) / session_id / "transcript.jsonl"

    def _sessions_directory(self, workspace_root: str | Path | None) -> Path:
        """Choose the storage namespace without requiring the workspace to exist."""
        if workspace_root is None:
            return self.data_root / "unbound" / "sessions"

        root = Path(workspace_root).expanduser().resolve()
        if self.data_root.is_relative_to(root):
            raise ValueError("transcript data directory must be outside the workspace")
        identity = hashlib.sha256(os.fsencode(str(root))).hexdigest()
        return self.data_root / "workspaces" / identity / "sessions"

    def open_session(self, *, workspace_root: str | Path | None, session_id: str) -> Transcript:
        """Create or reopen a transcript. None selects the unbound-session namespace."""
        path = self.session_path(workspace_root=workspace_root, session_id=session_id)
        if workspace_root is not None:
            workspace = Path(workspace_root).expanduser().resolve(strict=True)
            if not workspace.is_dir():
                raise ValueError("workspace_root must be a directory")
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        descriptor = os.open(path, os.O_CREAT | os.O_APPEND | os.O_WRONLY, 0o600)
        os.close(descriptor)
        return Transcript(path)

    def find_session(self, session_id: str) -> Transcript | None:
        """Find one session regardless of its workspace namespace."""
        try:
            unbound = self.session_path(workspace_root=None, session_id=session_id)
        except ValueError:
            return None
        bound = self.data_root.glob(f"workspaces/*/sessions/{session_id}/transcript.jsonl")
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
        for path in sessions.glob("*/transcript.jsonl"):
            session_id = path.parent.name
            if path.is_file() and _SESSION_ID.fullmatch(session_id):
                transcripts[session_id] = Transcript(path)
        return transcripts
