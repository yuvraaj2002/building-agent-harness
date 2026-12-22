"""Run named project checks from trusted host configuration."""

import os
import selectors
import signal
import subprocess
import time
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path

from harness.tools.tool_limits import ToolLimits
from harness.types.tool_result import ToolError

DEFAULT_MAX_BYTES = ToolLimits.CHECK_MAX_BYTES
DEFAULT_TIMEOUT_SECONDS = ToolLimits.CHECK_DEFAULT_TIMEOUT_SECONDS
MAX_TIMEOUT_SECONDS = ToolLimits.CHECK_MAX_TIMEOUT_SECONDS


def run_check_parameters(checks: Mapping[str, Sequence[str]]) -> dict[str, object]:
    """Describe the check names available to the model."""
    return {
        "type": "object",
        "additionalProperties": False,
        "properties": {
            "name": {"type": "string", "enum": sorted(checks), "description": "Configured check to run."},
            "max_bytes": {
                "type": "integer", "minimum": 1, "maximum": DEFAULT_MAX_BYTES,
                "description": f"Combined output byte cap (default {DEFAULT_MAX_BYTES}).",
            },
            "timeout_seconds": {
                "type": "integer", "minimum": 1, "maximum": MAX_TIMEOUT_SECONDS,
                "description": f"Maximum runtime in seconds (default {DEFAULT_TIMEOUT_SECONDS}).",
            },
        },
        "required": ["name"],
    }


def make_run_check(
    workspace: Path, checks: Mapping[str, Sequence[str]] | None = None,
) -> Callable[..., dict[str, object]]:
    """Bind a trusted workspace and host-configured absolute commands.

    Check programs can execute workspace code with the harness user's privileges.
    The command allowlist and reduced environment do not sandbox that code.
    """
    root = workspace.resolve()
    allowed: dict[str, tuple[str, ...]] = {}
    for name, argv in (checks or {}).items():
        if not isinstance(name, str) or not name or not isinstance(argv, Sequence):
            raise ValueError("each configured check requires a name and argument sequence")
        if isinstance(argv, str) or not argv or not all(isinstance(arg, str) and "\0" not in arg for arg in argv):
            raise ValueError("each configured check requires a nonempty sequence of string arguments")
        if not os.path.isabs(argv[0]):
            raise ValueError("each configured check requires an absolute executable path")
        allowed[name] = tuple(argv)

    def run_check(
        name: str, max_bytes: int = DEFAULT_MAX_BYTES, timeout_seconds: int = DEFAULT_TIMEOUT_SECONDS,
    ) -> dict[str, object]:
        argv = allowed.get(name)
        if argv is None:
            raise ToolError("invalid_arguments", f"unknown configured check: {name}")
        if type(max_bytes) is not int or not 1 <= max_bytes <= DEFAULT_MAX_BYTES:
            raise ToolError("invalid_arguments", f"max_bytes must be between 1 and {DEFAULT_MAX_BYTES}")
        if type(timeout_seconds) is not int or not 1 <= timeout_seconds <= MAX_TIMEOUT_SECONDS:
            raise ToolError("invalid_arguments", f"timeout_seconds must be between 1 and {MAX_TIMEOUT_SECONDS}")

        try:
            return _capture_check(argv, root, max_bytes, timeout_seconds)
        except FileNotFoundError as exc:
            if not root.is_dir():
                raise
            raise ToolError("dependency_missing", f"configured executable for check {name!r} was not found") from exc

    return run_check


def _capture_check(argv: tuple[str, ...], root: Path, limit: int, timeout: int) -> dict[str, object]:
    stdout = bytearray()
    stderr = bytearray()
    truncated = False
    timed_out = False
    exit_code = None
    deadline = time.monotonic() + timeout
    # Checks may execute workspace code. Avoid passing the harness environment to it.
    path = os.pathsep.join(
        directory for directory in os.get_exec_path() if os.path.isabs(directory)
    ) or os.defpath
    with subprocess.Popen(
        argv, cwd=root, env={"PATH": path}, stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True,
    ) as process:
        try:
            with selectors.DefaultSelector() as selector:
                selector.register(process.stdout, selectors.EVENT_READ, stdout)
                selector.register(process.stderr, selectors.EVENT_READ, stderr)
                while selector.get_map():
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        raise subprocess.TimeoutExpired(argv, timeout)
                    for key, _ in selector.select(remaining):
                        chunk = os.read(key.fd, 8192)
                        if not chunk:
                            selector.unregister(key.fileobj)
                            continue
                        available = limit - len(stdout) - len(stderr)
                        key.data.extend(chunk[:available])
                        truncated |= len(chunk) > available
                exit_code = process.wait(timeout=max(0, deadline - time.monotonic()))
        except subprocess.TimeoutExpired:
            timed_out = True
        finally:
            # Stop descendants that may still be running or holding open a pipe.
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass

    return {
        "exit_code": exit_code,
        "stdout": stdout.decode("utf-8", errors="replace"),
        "stderr": stderr.decode("utf-8", errors="replace"),
        "truncated": truncated,
        "timed_out": timed_out,
    }
