"""Read and write one session's JSONL event log."""

from __future__ import annotations

import errno
import os
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import BinaryIO

from harness.session_events.events import SessionEvent as TranscriptEvent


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
        (self.path.parent / "meta.json").unlink(missing_ok=True)
        try:
            (self.path.parent / "blobs").rmdir()
        except OSError as exc:
            if exc.errno not in (errno.ENOTEMPTY, errno.EEXIST, errno.ENOENT):
                raise
        try:
            self.path.parent.rmdir()
        except OSError as exc:
            if exc.errno not in (errno.ENOTEMPTY, errno.EEXIST, errno.ENOENT):
                raise
