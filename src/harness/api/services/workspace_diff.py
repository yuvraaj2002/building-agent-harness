"""Bounded, read-only file diffs for the workspace viewer."""

from __future__ import annotations

import difflib
import os
from pathlib import Path

from fastapi import HTTPException

from harness.api.services.files import WorkspaceFileService
from harness.api.store import SessionRepository
from harness.workspaces.paths import Workspace
from harness.types.tool_result import ToolError
from harness.workspaces.git import GitClient

MAX_DIFF_BYTES = 100_000
MAX_NEW_FILE_BYTES = 100_000


class WorkspaceDiffService:
    """Read a Git diff for a workspace file."""

    def get(self, session_id: str, store: SessionRepository, path: str) -> dict:
        """Compare a single workspace file with HEAD, including new untracked files."""
        workspace = Workspace(WorkspaceFileService.workspace_root(session_id, store))
        root = workspace.root
        try:
            target = workspace.resolve(path)
        except (ToolError, ValueError, OSError, RuntimeError) as exc:
            raise HTTPException(422, str(exc)) from exc

        # Keep the Git path lexical. Resolving a symlink can point at a different
        # tracked file, and following it for an untracked preview is ambiguous.
        requested = Path(path)
        if requested.is_absolute() or ".." in requested.parts or requested == Path("."):
            raise HTTPException(422, "Expected a workspace-relative file path.")
        lexical = root / requested
        if lexical != target or lexical.is_dir():
            raise HTTPException(422, "Expected a regular, non-symlink file path.")
        if target.exists() and not target.is_file():
            raise HTTPException(422, "Expected a regular file.")

        git = GitClient(root)
        result = {
            "path": requested.as_posix(), "is_git_repo": git.is_work_tree(),
            "kind": "unavailable", "diff": None, "truncated": False, "reason": None,
        }
        if not result["is_git_repo"]:
            result["reason"] = "Workspace is not a Git work tree."
            return result

        relative = requested.as_posix()
        prefix = ("--literal-pathspecs",)
        has_head = bool(git.run("rev-parse", "--verify", "HEAD", allow_failure=True).strip())
        if has_head:
            try:
                names = git.run(*prefix, "diff", "--relative", "--no-renames", "--no-ext-diff",
                                "--no-textconv", "--name-only", "-z", "HEAD", "--", relative)
                changed = [name for name in names.split(b"\0") if name]
                if changed and changed != [os.fsencode(relative)]:
                    raise HTTPException(422, "Expected a single file path.")
                patch = git.run(*prefix, "diff", "--relative", "--no-ext-diff", "--no-textconv",
                                "--no-color", "--no-renames", "HEAD", "--", relative)
            except HTTPException as exc:
                if exc.status_code != 413:
                    raise
                result.update(truncated=True, reason="Diff exceeds the Git output limit.")
                return result
        else:
            patch = b""

        if patch:
            if b"\nBinary files " in patch or b"\nGIT binary patch" in patch:
                result.update(kind="binary", reason="Binary files cannot be shown as a text diff.")
                return result
            try:
                patch.decode("utf-8")
            except UnicodeDecodeError:
                result.update(kind="binary", reason="File is not UTF-8 text.")
                return result
            result.update(kind="text", diff=patch[:MAX_DIFF_BYTES].decode("utf-8", errors="ignore"),
                          truncated=len(patch) > MAX_DIFF_BYTES)
            return result

        # Git diff HEAD omits untracked files, including files in an unborn repo.
        # Check Git's index and ignore rules before reading a new file.
        others = git.run(*prefix, "ls-files", "--others", "--exclude-standard", "-z", "--", relative)
        indexed = git.run(*prefix, "ls-files", "--cached", "-z", "--", relative)
        names = (others if has_head else others + indexed).split(b"\0")
        if os.fsencode(relative) not in names or not target.is_file():
            result.update(kind="text", diff="")
            return result
        try:
            with target.open("rb") as file:
                data = file.read(MAX_NEW_FILE_BYTES + 1)
        except OSError as exc:
            raise HTTPException(422, f"Could not read file: {relative}") from exc
        if b"\0" in data:
            result.update(kind="binary", reason="Binary files cannot be shown as a text diff.")
            return result
        truncated = len(data) > MAX_NEW_FILE_BYTES
        try:
            content = data[:MAX_NEW_FILE_BYTES].decode("utf-8")
        except UnicodeDecodeError as exc:
            if truncated and exc.end == MAX_NEW_FILE_BYTES:
                content = data[:exc.start].decode("utf-8", errors="replace")
            else:
                result.update(kind="binary", reason="File is not UTF-8 text.")
                return result
        lines = difflib.unified_diff([], content.splitlines(keepends=True), fromfile="/dev/null",
                                     tofile=f"b/{relative}")
        output = bytearray()
        for line in lines:
            chunk = line.encode("utf-8")
            if not chunk.endswith(b"\n"):
                chunk += b"\n\\ No newline at end of file\n"
            remaining = MAX_DIFF_BYTES - len(output)
            if len(chunk) > remaining:
                output.extend(chunk[:remaining])
                truncated = True
                break
            output.extend(chunk)
        result.update(kind="text", diff=output.decode("utf-8", errors="ignore"), truncated=truncated)
        return result
