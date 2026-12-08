from __future__ import annotations

import hashlib
import os
import re
import sys
from pathlib import Path

from harness.events import SessionEvent

# Compatibility name for callers and existing JSONL records.
TranscriptEvent = SessionEvent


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
    No transcript content is truncated or rewritten by this module.
    """

    def __init__(self, path: Path) -> None:
        self.path = path

    def append(self, event: TranscriptEvent) -> None:
        # The current local harness targets macOS/Linux. Fail explicitly elsewhere.
        import fcntl

        encoded = (event.model_dump_json() + "\n").encode("utf-8")
        with self.path.open("r+b") as stream:
            fcntl.flock(stream.fileno(), fcntl.LOCK_EX)
            try:
                stream.seek(0, os.SEEK_END)
                if stream.tell():
                    stream.seek(-1, os.SEEK_END)
                    if stream.read(1) != b"\n":
                        raise ValueError(f"Incomplete transcript tail requires recovery: {self.path}")
                stream.seek(0, os.SEEK_END)
                stream.write(encoded)
                stream.flush()
                os.fsync(stream.fileno())
            finally:
                fcntl.flock(stream.fileno(), fcntl.LOCK_UN)

    def read_events(self) -> list[TranscriptEvent]:
        import fcntl

        with self.path.open("rb") as stream:
            fcntl.flock(stream.fileno(), fcntl.LOCK_SH)
            try:
                content = stream.read()
            finally:
                fcntl.flock(stream.fileno(), fcntl.LOCK_UN)
        if content and not content.endswith(b"\n"):
            raise ValueError(f"Incomplete transcript tail requires recovery: {self.path}")
        return [TranscriptEvent.model_validate_json(line) for line in content.splitlines()]


class TranscriptStore:
    def __init__(self, data_root: str | Path | None = None) -> None:
        self.data_root = Path(data_root).expanduser().resolve() if data_root is not None else application_data_dir()

    def session_path(self, *, workspace_root: str | Path | None, session_id: str) -> Path:
        """Resolve a transcript location without creating files or requiring a live repo."""
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,127}", session_id):
            raise ValueError("session_id must be a safe identifier of at most 128 characters")
        if workspace_root is None:
            return self.data_root / "unbound" / "sessions" / session_id / "transcript.jsonl"
        root = Path(workspace_root).expanduser().resolve()
        if self.data_root.is_relative_to(root):
            raise ValueError("transcript data directory must be outside the workspace")
        identity = hashlib.sha256(os.fsencode(str(root))).hexdigest()
        return self.data_root / "workspaces" / identity / "sessions" / session_id / "transcript.jsonl"

    def open_session(self, *, workspace_root: str | Path | None, session_id: str) -> Transcript:
        """Create or reopen a transcript. None selects the unbound-session namespace."""
        path = self.session_path(workspace_root=workspace_root, session_id=session_id)
        if workspace_root is not None and not Path(workspace_root).expanduser().resolve(strict=True).is_dir():
            raise ValueError("workspace_root must be a directory")
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        descriptor = os.open(path, os.O_CREAT | os.O_APPEND | os.O_WRONLY, 0o600)
        os.close(descriptor)
        return Transcript(path)
