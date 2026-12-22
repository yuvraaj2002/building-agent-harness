import codecs
from collections.abc import Callable
from pathlib import Path
from typing import BinaryIO

from harness.tools.tool_limits import ToolLimits
from harness.types.tool_result import ToolError
from harness.workspaces.paths import Workspace

DEFAULT_MAX_BYTES = ToolLimits.READ_MAX_BYTES
MAX_LINE_NUMBER = ToolLimits.READ_MAX_LINE

READ_FILE_PARAMETERS: dict[str, object] = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "path": {
            "type": "string",
            "minLength": 1,
            "maxLength": ToolLimits.PATH_CHARS,
            "description": "File path relative to the workspace root.",
        },
        "start_line": {
            "type": "integer",
            "minimum": 1,
            "maximum": MAX_LINE_NUMBER,
            "description": "First line to read (1-based, inclusive; default 1).",
        },
        "end_line": {
            "type": "integer",
            "minimum": 1,
            "maximum": MAX_LINE_NUMBER,
            "description": "Last line to read (inclusive; defaults to end of file).",
        },
        "byte_offset": {
            "type": "integer",
            "minimum": 0,
            "maximum": ToolLimits.READ_MAX_BYTE_OFFSET,
            "description": (
                "Start byte for a structured page. Pass 0 to start, then use next_byte_offset. "
                "Cannot be combined with start_line or end_line."
            ),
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


def make_read_file(workspace: Path) -> Callable[..., str | dict[str, object]]:
    """Build a read_file tool bound to a workspace root."""

    paths = Workspace(workspace)

    def read_file(
        path: str,
        max_bytes: int = DEFAULT_MAX_BYTES,
        start_line: int | None = None,
        end_line: int | None = None,
        byte_offset: int | None = None,
    ) -> str | dict[str, object]:
        if max_bytes <= 0:
            raise ValueError("max_bytes must be positive")

        if byte_offset is not None and (start_line is not None or end_line is not None):
            raise ToolError("invalid_arguments", "byte_offset cannot be combined with a line range")
        if start_line is None:
            start_line = 1
        if start_line < 1 or (end_line is not None and end_line < start_line):
            raise ToolError("invalid_arguments", "end_line must be greater than or equal to start_line (both 1-based)")

        target = paths.resolve(path)
        if not target.exists():
            raise FileNotFoundError(f"file not found: {path}")
        if not target.is_file():
            raise IsADirectoryError(f"not a file: {path}")

        with target.open("rb") as stream:
            if byte_offset is not None:
                if byte_offset >= target.stat().st_size:
                    return {"text": "", "byte_offset": byte_offset, "next_byte_offset": None}
                stream.seek(byte_offset)
                data = stream.read(max_bytes + 1)
            elif start_line == 1 and end_line is None:
                data = stream.read(max_bytes + 1)
            else:
                data = _read_lines(stream, start_line, end_line, max_bytes)
            size = target.stat().st_size
        if b"\x00" in data[: min(len(data), max_bytes)]:
            raise ToolError("binary_file", f"binary file rejected: {path}")

        chunk = data[:max_bytes]
        truncated = len(data) > max_bytes
        decoder = codecs.getincrementaldecoder("utf-8")()
        text = decoder.decode(chunk, final=not truncated)
        if byte_offset is not None:
            consumed = len(chunk) - len(decoder.getstate()[0])
            if truncated and not consumed:
                raise ToolError("invalid_arguments", "max_bytes is too small for the next UTF-8 character; use at least 4")
            return {
                "text": text,
                "byte_offset": byte_offset,
                "next_byte_offset": byte_offset + consumed if truncated else None,
            }
        if truncated:
            if start_line != 1 or end_line is not None:
                return f"{text}\n\n[truncated: selected lines exceed {max_bytes} bytes]"
            consumed = len(chunk) - len(decoder.getstate()[0])
            return f"{text}\n\n[truncated: showing {consumed} of {size} bytes; resume with byte_offset={consumed}]"
        return text

    return read_file


def _read_lines(
    stream: BinaryIO, start_line: int, end_line: int | None, max_bytes: int,
) -> bytes:
    """Scan LF-delimited lines with bounded memory, including arbitrarily long lines.

    CRLF terminators are preserved. A start beyond EOF returns an empty result.
    Locating a late line requires scanning its preceding bytes, but never loading
    them all. At most one chunk is read ahead of the selected range.
    """
    line = 1
    selected = bytearray()
    while chunk := stream.read(ToolLimits.READ_SCAN_CHUNK_BYTES):
        cursor = 0
        while cursor < len(chunk):
            newline = chunk.find(b"\n", cursor)
            stop = len(chunk) if newline == -1 else newline + 1
            if line >= start_line:
                remaining = max_bytes + 1 - len(selected)
                selected.extend(chunk[cursor:min(stop, cursor + remaining)])
                if len(selected) > max_bytes:
                    return bytes(selected)
            if newline != -1:
                if end_line is not None and line >= end_line:
                    return bytes(selected)
                line += 1
            cursor = stop
    return bytes(selected)
