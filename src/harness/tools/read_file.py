import codecs
from collections.abc import Callable

from harness.tools.errors import ToolError
from pathlib import Path

from harness.tools.workspace import resolve_in_workspace

DEFAULT_MAX_BYTES = 50_000

READ_FILE_PARAMETERS: dict[str, object] = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "path": {
            "type": "string",
            "minLength": 1,
            "maxLength": 4096,
            "description": "File path relative to the workspace root.",
        },
        "max_bytes": {
            "type": "integer",
            "minimum": 1,
            "maximum": DEFAULT_MAX_BYTES,
            "description": f"Maximum bytes to read (default {DEFAULT_MAX_BYTES}).",
        },
    },
    "required": ["path"],
}


def make_read_file(workspace: Path) -> Callable[..., str]:
    """Build a read_file tool bound to a workspace root."""

    root = workspace.resolve()

    def read_file(path: str, max_bytes: int = DEFAULT_MAX_BYTES) -> str:
        if max_bytes <= 0:
            raise ValueError("max_bytes must be positive")

        target = resolve_in_workspace(root, path)
        if not target.exists():
            raise FileNotFoundError(f"file not found: {path}")
        if not target.is_file():
            raise IsADirectoryError(f"not a file: {path}")

        with target.open("rb") as stream:
            data = stream.read(max_bytes + 1)
            size = target.stat().st_size
        if b"\x00" in data[: min(len(data), max_bytes)]:
            raise ToolError("binary_file", f"binary file rejected: {path}")

        chunk = data[:max_bytes]
        text = codecs.getincrementaldecoder("utf-8")().decode(chunk, final=len(data) <= max_bytes)
        if len(data) > max_bytes:
            return f"{text}\n\n[truncated: showing {max_bytes} of {size} bytes]"
        return text

    return read_file
