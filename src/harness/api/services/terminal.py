"""PTY-backed terminal session management for workspace shells."""

from __future__ import annotations

import asyncio
import codecs
import errno
import os
import shutil
import signal
import struct
import sys
import threading
import time
from abc import ABC, abstractmethod
from pathlib import Path
from typing import Any

if sys.platform != "win32":
    import fcntl
    import pty
    import termios


def _clamp_dimensions(cols: int, rows: int) -> tuple[int, int]:
    """Clamp terminal dimensions to the supported 1..500 range."""
    return max(1, min(500, int(cols))), max(1, min(500, int(rows)))


def _resolve_posix_shell() -> str:
    candidate = os.environ.get("SHELL") or "/bin/zsh"
    if os.path.isfile(candidate) and os.access(candidate, os.X_OK):
        return candidate
    return "/bin/sh"


def _resolve_windows_shell() -> str:
    comspec = os.environ.get("COMSPEC")
    if comspec:
        return comspec
    for candidate in ("powershell.exe", "cmd.exe"):
        resolved = shutil.which(candidate)
        if resolved:
            return resolved
    return "cmd.exe"


class TerminalSession(ABC):
    """Abstract interface and platform factory for PTY terminal sessions."""

    @classmethod
    def spawn(
        cls,
        workspace_path: str | Path,
        *,
        cols: int = 80,
        rows: int = 24,
    ) -> TerminalSession:
        """Spawn an interactive shell in ``workspace_path`` attached to a PTY."""
        if sys.platform == "win32":
            return WindowsTerminalSession.spawn(workspace_path, cols=cols, rows=rows)
        return PosixTerminalSession.spawn(workspace_path, cols=cols, rows=rows)

    @abstractmethod
    async def read(self) -> str | None:
        """Return the next decoded UTF-8 chunk, or ``None`` on PTY EOF."""

    @abstractmethod
    def write(self, data: str) -> None:
        """Write UTF-8 text to the PTY."""

    @abstractmethod
    def resize(self, cols: int, rows: int) -> None:
        """Resize the PTY window, clamping dimensions to 1..500."""

    @abstractmethod
    async def wait_exit(self) -> int:
        """Wait briefly for the child process to exit and return its exit code."""

    @abstractmethod
    async def close(self) -> int | None:
        """Terminate the child process and close the PTY."""


class PosixTerminalSession(TerminalSession):
    """Manage a single POSIX PTY child shell process and non-blocking I/O."""

    def __init__(self, *, pid: int, master_fd: int, loop: asyncio.AbstractEventLoop) -> None:
        self._pid = pid
        self._master_fd = master_fd
        self._loop = loop
        self._decoder = codecs.getincrementaldecoder("utf-8")("replace")
        self._output_queue: asyncio.Queue[str | None] = asyncio.Queue()
        self._closed = False
        self._eof_sent = False
        self._reader_registered = False
        self._exit_code: int | None = None

    @classmethod
    def spawn(
        cls,
        workspace_path: str | Path,
        *,
        cols: int = 80,
        rows: int = 24,
    ) -> PosixTerminalSession:
        """Fork an interactive shell in ``workspace_path`` attached to a new PTY."""
        shell = _resolve_posix_shell()
        cwd = str(workspace_path)
        pid, master_fd = pty.fork()
        if pid == 0:
            try:
                os.chdir(cwd)
                os.environ["TERM"] = "xterm-256color"
                os.environ["COLORTERM"] = "truecolor"
                os.execv(shell, [shell, "-i"])
            except BaseException:
                os._exit(127)

        flags = fcntl.fcntl(master_fd, fcntl.F_GETFL)
        fcntl.fcntl(master_fd, fcntl.F_SETFL, flags | os.O_NONBLOCK)

        session = cls(pid=pid, master_fd=master_fd, loop=asyncio.get_running_loop())
        session.resize(cols, rows)
        session._start_reading()
        return session

    def _start_reading(self) -> None:
        if not self._reader_registered and self._master_fd >= 0:
            self._loop.add_reader(self._master_fd, self._on_readable)
            self._reader_registered = True

    def _remove_reader(self) -> None:
        if self._reader_registered and self._master_fd >= 0:
            self._reader_registered = False
            try:
                self._loop.remove_reader(self._master_fd)
            except (ValueError, RuntimeError):
                pass

    def _on_readable(self) -> None:
        if self._master_fd < 0:
            return
        try:
            data = os.read(self._master_fd, 4096)
        except BlockingIOError:
            return
        except OSError as exc:
            if exc.errno in (errno.EIO, errno.EBADF):
                self._finish_reading()
                return
            self._finish_reading()
            return
        if not data:
            self._finish_reading()
            return
        text = self._decoder.decode(data, final=False)
        if text:
            self._output_queue.put_nowait(text)

    def _finish_reading(self) -> None:
        if self._eof_sent:
            return
        self._eof_sent = True
        self._remove_reader()
        tail = self._decoder.decode(b"", final=True)
        if tail:
            self._output_queue.put_nowait(tail)
        self._output_queue.put_nowait(None)

    async def read(self) -> str | None:
        """Return the next decoded UTF-8 chunk, or ``None`` on PTY EOF."""
        return await self._output_queue.get()

    def write(self, data: str) -> None:
        """Write UTF-8 text to the PTY master descriptor."""
        if self._closed or self._master_fd < 0 or not data:
            return
        view = memoryview(data.encode("utf-8"))
        while view:
            try:
                written = os.write(self._master_fd, view)
            except (BlockingIOError, OSError):
                break
            if written <= 0:
                break
            view = view[written:]

    def resize(self, cols: int, rows: int) -> None:
        """Resize the PTY window, clamping dimensions to 1..500."""
        if self._closed or self._master_fd < 0:
            return
        clamped_cols, clamped_rows = _clamp_dimensions(cols, rows)
        winsize = struct.pack("HHHH", clamped_rows, clamped_cols, 0, 0)
        try:
            fcntl.ioctl(self._master_fd, termios.TIOCSWINSZ, winsize)
        except OSError:
            pass

    def _try_waitpid(self) -> bool:
        if self._pid <= 0:
            self._exit_code = 0 if self._exit_code is None else self._exit_code
            return True
        try:
            waited_pid, status = os.waitpid(self._pid, os.WNOHANG)
        except ChildProcessError:
            self._exit_code = 0 if self._exit_code is None else self._exit_code
            return True
        if waited_pid == self._pid:
            self._exit_code = os.waitstatus_to_exitcode(status)
            return True
        return False

    async def wait_exit(self) -> int:
        """Reap the child process if it has exited and return its exit code."""
        if self._exit_code is not None:
            return self._exit_code
        for _ in range(20):
            if self._try_waitpid():
                return self._exit_code if self._exit_code is not None else 0
            await asyncio.sleep(0.01)
        return 0

    def _close_fd(self) -> None:
        fd = self._master_fd
        if fd >= 0:
            self._master_fd = -1
            try:
                os.close(fd)
            except OSError:
                pass

    async def close(self) -> int | None:
        """Terminate the child process and close the PTY master descriptor."""
        if self._closed:
            return self._exit_code
        self._closed = True
        self._remove_reader()
        self._close_fd()

        if self._pid > 0 and self._exit_code is None and not self._try_waitpid():
            try:
                os.kill(self._pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
            for _ in range(20):
                if self._try_waitpid():
                    break
                await asyncio.sleep(0.01)
            else:
                try:
                    os.kill(self._pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                try:
                    _, status = os.waitpid(self._pid, 0)
                    self._exit_code = os.waitstatus_to_exitcode(status)
                except ChildProcessError:
                    pass

        self._finish_reading()
        return self._exit_code


class WindowsTerminalSession(TerminalSession):
    """Manage a single Windows ConPTY child shell process via ``pywinpty``."""

    def __init__(self, *, pty_proc: Any, loop: asyncio.AbstractEventLoop) -> None:
        self._pty = pty_proc
        self._loop = loop
        self._decoder = codecs.getincrementaldecoder("utf-8")("replace")
        self._output_queue: asyncio.Queue[str | None] = asyncio.Queue()
        self._closed = False
        self._eof_sent = False
        self._exit_code: int | None = None
        self._reader_thread: threading.Thread | None = None

    @classmethod
    def spawn(
        cls,
        workspace_path: str | Path,
        *,
        cols: int = 80,
        rows: int = 24,
    ) -> WindowsTerminalSession:
        """Spawn an interactive shell in ``workspace_path`` attached to ConPTY."""
        import winpty  # type: ignore[import-not-found]

        clamped_cols, clamped_rows = _clamp_dimensions(cols, rows)
        shell = _resolve_windows_shell()
        pty_proc = winpty.PTY(clamped_cols, clamped_rows)
        pty_proc.spawn(shell, cwd=str(workspace_path))

        session = cls(pty_proc=pty_proc, loop=asyncio.get_running_loop())
        session._start_reading()
        return session

    def _start_reading(self) -> None:
        if self._reader_thread is not None:
            return
        thread = threading.Thread(target=self._read_loop, daemon=True)
        self._reader_thread = thread
        thread.start()

    def _enqueue_threadsafe(self, text: str) -> None:
        try:
            self._loop.call_soon_threadsafe(self._output_queue.put_nowait, text)
        except RuntimeError:
            pass

    def _read_exit_status(self) -> int | None:
        try:
            status = self._pty.get_exitstatus()
        except Exception:
            return None
        return int(status) if status is not None else None

    def _read_loop(self) -> None:
        try:
            while not self._closed:
                try:
                    chunk = self._pty.read()
                except EOFError:
                    break
                except Exception:
                    if not self._pty.isalive():
                        break
                    time.sleep(0.01)
                    continue

                if chunk:
                    text = (
                        self._decoder.decode(chunk, final=False)
                        if isinstance(chunk, bytes)
                        else str(chunk)
                    )
                    if text:
                        self._enqueue_threadsafe(text)
                else:
                    if not self._pty.isalive():
                        break
                    time.sleep(0.01)
        finally:
            exit_status = self._read_exit_status()
            try:
                self._loop.call_soon_threadsafe(self._finish_reading, exit_status)
            except RuntimeError:
                pass

    def _finish_reading(self, exit_status: int | None = None) -> None:
        if exit_status is not None and self._exit_code is None:
            self._exit_code = exit_status
        if self._eof_sent:
            return
        self._eof_sent = True
        tail = self._decoder.decode(b"", final=True)
        if tail:
            self._output_queue.put_nowait(tail)
        self._output_queue.put_nowait(None)

    async def read(self) -> str | None:
        """Return the next decoded UTF-8 chunk, or ``None`` on PTY EOF."""
        return await self._output_queue.get()

    def write(self, data: str) -> None:
        """Write UTF-8 text to the ConPTY input stream."""
        if self._closed or not data:
            return
        try:
            self._pty.write(data)
        except (OSError, EOFError):
            pass

    def resize(self, cols: int, rows: int) -> None:
        """Resize the ConPTY window, clamping dimensions to 1..500."""
        if self._closed:
            return
        clamped_cols, clamped_rows = _clamp_dimensions(cols, rows)
        try:
            self._pty.set_size(clamped_cols, clamped_rows)
        except OSError:
            pass

    async def wait_exit(self) -> int:
        """Wait briefly for the ConPTY process to exit and return its exit code."""
        if self._exit_code is not None:
            return self._exit_code
        for _ in range(20):
            if not self._pty.isalive():
                status = self._read_exit_status()
                self._exit_code = status if status is not None else 0
                return self._exit_code
            await asyncio.sleep(0.01)
        return self._exit_code if self._exit_code is not None else 0

    async def close(self) -> int | None:
        """Close the ConPTY instance and signal EOF to any readers."""
        if self._closed:
            return self._exit_code
        self._closed = True

        close_fn = getattr(self._pty, "close", None)
        if callable(close_fn):
            try:
                close_fn()
            except Exception:
                pass

        if self._exit_code is None:
            self._exit_code = self._read_exit_status()

        self._finish_reading(self._exit_code)
        return self._exit_code


class TerminalManager:
    """Track and clean up active PTY terminal sessions."""

    def __init__(self) -> None:
        self._sessions: set[TerminalSession] = set()

    def spawn(
        self,
        workspace_path: str | Path,
        *,
        cols: int = 80,
        rows: int = 24,
    ) -> TerminalSession:
        """Create and register a new :class:`TerminalSession`."""
        session = TerminalSession.spawn(workspace_path, cols=cols, rows=rows)
        self._sessions.add(session)
        return session

    async def close_session(self, session: TerminalSession) -> None:
        """Close ``session`` and remove it from active tracking."""
        self._sessions.discard(session)
        await session.close()

    async def close_all(self) -> None:
        """Close all tracked terminal sessions."""
        sessions = list(self._sessions)
        self._sessions.clear()
        for session in sessions:
            await session.close()
