"""Shared byte pagination for text returned by Git tools."""

import codecs

from harness.tools.tool_limits import ToolLimits
from harness.types.tool_result import ToolError

GIT_BYTE_OFFSET_PARAMETER = {
    "type": "integer",
    "minimum": 0,
    "maximum": ToolLimits.GIT_MAX_BYTE_OFFSET,
    "description": (
        "Pass 0 to start a structured byte page, then pass back next_byte_offset "
        "with the same query. Use max_bytes of at least 4 for UTF-8."
    ),
}


def format_git_text(
    output: bytes, truncated: bool, max_bytes: int, byte_offset: int | None, *, errors: str = "replace",
) -> str | dict[str, object]:
    decoder = codecs.getincrementaldecoder("utf-8")(errors=errors)
    text = decoder.decode(output, final=not truncated)
    if byte_offset is None:
        return f"{text}\n\n[truncated: output exceeded {max_bytes} bytes]" if truncated else text

    consumed = len(output) - len(decoder.getstate()[0])
    if truncated and not consumed:
        raise ToolError("invalid_arguments", "max_bytes is too small for the next UTF-8 character; use at least 4")
    candidate = byte_offset + consumed
    can_continue = truncated and candidate <= ToolLimits.GIT_MAX_BYTE_OFFSET
    return {
        "text": text,
        "byte_offset": byte_offset,
        "next_byte_offset": candidate if can_continue else None,
        "truncated": truncated,
    }
