"""Batch the existing safe file reader; retain per-file errors."""
from pathlib import Path

from harness.tools.read_file import make_read_file, READ_FILE_PARAMETERS
from harness.tools.registry import ToolRegistry
from harness.types import ToolCall, ToolSpec

READ_FILES_PARAMETERS = {
    "type": "object", "additionalProperties": False,
    "properties": {
        "files": {
            "type": "array", "minItems": 1, "maxItems": 10,
            "description": "Up to ten files, each with an optional inclusive line range.",
            "items": {
                "type": "object", "additionalProperties": False,
                "properties": {key: value for key, value in READ_FILE_PARAMETERS["properties"].items()
                               if key != "max_bytes"},
                "required": ["path"],
            },
        },
        "max_bytes_per_file": {"type": "integer", "minimum": 1, "maximum": 4000,
                               "description": "Content cap per file, default 4000 bytes; at most 40000 content bytes per batch."},
    }, "required": ["files"],
}


def make_read_files(workspace: Path):
    reader = ToolRegistry()
    reader.register(ToolSpec(name="read_file", description="Read one file",
                             parameters=READ_FILE_PARAMETERS, handler=make_read_file(workspace)))

    def read_files(files: list[dict], max_bytes_per_file: int = 4000):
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
