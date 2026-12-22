"""Expose one or more reads through the same workspace tool."""
from pathlib import Path

from harness.tools.read_file import make_read_file, READ_FILE_PARAMETERS
from harness.tools.registry import ToolRegistry
from harness.tools.tool_limits import ToolLimits
from harness.types import ToolCall, ToolSpec
from harness.types.tool_result import ToolError

READ_FILES_PARAMETERS = {
    "type": "object", "additionalProperties": False,
    "properties": {
        "files": {
            "type": "array", "minItems": 1, "maxItems": ToolLimits.BATCH_MAX_FILES,
            "description": "Files to read, each with an optional inclusive line range or byte offset.",
            "items": {
                "type": "object", "additionalProperties": False,
                "properties": {key: value for key, value in READ_FILE_PARAMETERS["properties"].items()
                               if key != "max_bytes"},
                "required": ["path"],
            },
        },
        "max_bytes_per_file": {
            "type": "integer", "minimum": 1, "maximum": ToolLimits.READ_MAX_BYTES,
            "description": (
                f"Content cap per file. Default and maximum: {ToolLimits.READ_MAX_BYTES} bytes for one item, "
                f"or {ToolLimits.BATCH_MAX_BYTES_PER_FILE} bytes per item for two or more items."
            ),
        },
    }, "required": ["files"],
}


def make_read_files(workspace: Path):
    reader = ToolRegistry()
    reader.register(ToolSpec(name="read_file", description="Read one file",
                             parameters=READ_FILE_PARAMETERS, handler=make_read_file(workspace)))

    def read_files(files: list[dict], max_bytes_per_file: int | None = None):
        limit = ToolLimits.READ_MAX_BYTES if len(files) == 1 else ToolLimits.BATCH_MAX_BYTES_PER_FILE
        if max_bytes_per_file is None:
            max_bytes_per_file = limit
        elif max_bytes_per_file > limit:
            raise ToolError("invalid_arguments", f"max_bytes_per_file must be at most {limit} for {len(files)} items")

        results = []
        for index, item in enumerate(files):
            observation = reader.execute(ToolCall(
                id=str(index), name="read_file",
                arguments={**item, "max_bytes": max_bytes_per_file},
            ))
            results.append({
                "path": item["path"], "content": observation.result,
                "error": observation.error, "error_code": observation.error_code,
            })
        return {"files": results}

    return read_files
