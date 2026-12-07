from __future__ import annotations

import shutil
import subprocess
from collections.abc import Callable
from pathlib import Path

from harness.tools.workspace import resolve_in_workspace

DEFAULT_MAX_BYTES = 50_000

GIT_DIFF_PARAMETERS: dict[str, object] = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "path": {
            "type": "string",
            "minLength": 1,
            "maxLength": 4096,
            "description": (
                "Workspace-relative file or directory to limit the diff. Defaults to '.'."
            ),
        },
        "staged": {
            "type": "boolean",
            "description": "If true, show staged (--cached) diff instead of unstaged.",
        },
        "max_bytes": {
            "type": "integer",
            "minimum": 1,
            "maximum": DEFAULT_MAX_BYTES,
            "description": f"Maximum bytes to return (default {DEFAULT_MAX_BYTES}).",
        },
    },
    "required": [],
}


def make_git_diff(workspace: Path) -> Callable[..., str]:
    """Build a git_diff tool bound to a workspace root (requires a git work tree)."""

    root = workspace.resolve()

    def git_diff(
        path: str = ".",
        staged: bool = False,
        max_bytes: int = DEFAULT_MAX_BYTES,
    ) -> str:
        if max_bytes <= 0:
            raise ValueError("max_bytes must be positive")
        if shutil.which("git") is None:
            raise RuntimeError("git executable not found on PATH")

        target = resolve_in_workspace(root, path)
        rel = target.relative_to(root).as_posix()
        if rel == ".":
            pathspec = "."
        else:
            pathspec = rel

        _require_git_work_tree(root)

        argv = ["git", "--literal-pathspecs", "-C", str(root), "diff",
                "--no-ext-diff", "--no-textconv", "--no-color"]
        if staged:
            argv.append("--cached")
        argv.extend(["--", pathspec])

        completed = subprocess.run(  # noqa: S603 - fixed argv, no shell
            argv,
            check=False,
            capture_output=True,
            text=True,
            timeout=30,
        )
        if completed.returncode not in (0, 1):
            # git diff uses 0 = clean/ok, 1 sometimes for diffs with --exit-code;
            # without --exit-code, non-zero is an error.
            err = (completed.stderr or completed.stdout or "git diff failed").strip()
            raise RuntimeError(err)

        text = completed.stdout or ""
        if not text.strip():
            kind = "staged" if staged else "unstaged"
            return f"(no {kind} changes under {pathspec})"

        encoded = text.encode("utf-8")
        if len(encoded) > max_bytes:
            clipped = encoded[:max_bytes].decode("utf-8", errors="replace")
            return (
                f"{clipped}\n\n"
                f"[truncated: showing {max_bytes} of {len(encoded)} bytes]"
            )
        return text

    return git_diff


def _require_git_work_tree(root: Path) -> None:
    probe = subprocess.run(  # noqa: S603 - fixed argv, no shell
        ["git", "-C", str(root), "rev-parse", "--is-inside-work-tree"],
        check=False,
        capture_output=True,
        text=True,
        timeout=10,
    )
    if probe.returncode != 0 or probe.stdout.strip() != "true":
        detail = (probe.stderr or probe.stdout or "not a git repository").strip()
        raise RuntimeError(f"workspace is not a git work tree: {detail}")
