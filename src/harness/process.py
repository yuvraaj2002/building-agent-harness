"""Capture subprocess output with bounded buffers and a wall-clock deadline."""

import os
import selectors
import subprocess
import time


def capture_bounded(
    argv: list[str], limit: int, timeout: float, *, stdout_offset: int = 0,
) -> tuple[int, bytes, bytes, bool]:
    """Capture a bounded window; discard preceding stdout without buffering it."""
    if stdout_offset < 0:
        raise ValueError("stdout_offset must not be negative")
    with subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=subprocess.PIPE) as process:
        buffers = [bytearray(), bytearray()]
        truncated = False
        deadline = time.monotonic() + timeout
        try:
            with selectors.DefaultSelector() as selector:
                selector.register(process.stdout, selectors.EVENT_READ, 0)
                selector.register(process.stderr, selectors.EVENT_READ, 1)
                while selector.get_map():
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        raise subprocess.TimeoutExpired(argv, timeout)
                    for key, _ in selector.select(remaining):
                        buffer = buffers[key.data]
                        skip = stdout_offset if key.data == 0 else 0
                        size = min(8192, skip if skip else limit + 1 - len(buffer))
                        chunk = os.read(key.fileobj.fileno(), size)
                        if not chunk:
                            selector.unregister(key.fileobj)
                            continue
                        if skip:
                            stdout_offset -= len(chunk)
                            continue
                        buffer.extend(chunk)
                        if len(buffer) > limit:
                            truncated = True
                            break
                    if truncated:
                        break
            if truncated:
                process.kill()
            process.wait(timeout=max(0.001, deadline - time.monotonic()))
        finally:
            if process.poll() is None:
                process.kill()
                process.wait()
        return process.returncode, bytes(buffers[0][:limit]), bytes(buffers[1][:limit]), truncated
