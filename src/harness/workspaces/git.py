"""Bounded Git operations for a workspace."""

import os
import shutil
import subprocess
from pathlib import Path

from fastapi import HTTPException

from harness.process import capture_bounded
from harness.tools.tool_limits import ToolLimits


class GitClient:
    def __init__(self, directory: Path) -> None:
        self.directory = directory

    @staticmethod
    def available() -> bool:
        return shutil.which("git") is not None

    def is_work_tree(self) -> bool:
        return self.available() and self._run(
            "rev-parse", "--is-inside-work-tree", allow_failure=True,
        ).strip() == b"true"

    def current_branch(self) -> str | None:
        """Return the branch name, or None for a detached HEAD."""
        return self._run("symbolic-ref", "--quiet", "--short", "HEAD", allow_failure=True).decode(
            errors="replace",
        ).strip() or None

    def _capture(self, *args: str, limit: int, offset: int = 0) -> tuple[int, bytes, bytes, bool]:
        # Ignore inherited Git overrides and disable hooks and filesystem monitors.
        argv = [
            "env", *[f"-u{key}" for key in os.environ if key.startswith("GIT_")],
            "GIT_NO_LAZY_FETCH=1", "GIT_TERMINAL_PROMPT=0", "git", "--no-optional-locks",
            "-c", "core.hooksPath=/dev/null", "-c", "core.fsmonitor=false",
            "-c", "submodule.recurse=false", "-C", str(self.directory), *args,
        ]
        try:
            return capture_bounded(argv, limit, ToolLimits.GIT_TIMEOUT_SECONDS, stdout_offset=offset)
        except FileNotFoundError:
            raise HTTPException(503, "Git is unavailable.") from None
        except subprocess.TimeoutExpired:
            raise HTTPException(408, "Git operation timed out.") from None

    def _run(self, *args: str, allow_failure: bool = False) -> bytes:
        code, stdout, _, truncated = self._capture(*args, limit=ToolLimits.GIT_CLIENT_MAX_BYTES)
        if truncated:
            raise HTTPException(413, "Git output exceeds the output limit.")
        if code and not allow_failure:
            raise HTTPException(400, "Git operation failed. Check repository access and available disk space.")
        return stdout if code == 0 else b""

    def _filter_overrides(self) -> list[str]:
        # Status and checkout can invoke configured filters.
        keys = self._run(
            "config", "--name-only", "--get-regexp",
            r"^filter\..*\.(clean|smudge|process|required)$", allow_failure=True,
        )
        overrides: list[str] = []
        for key in keys.decode().splitlines():
            overrides.extend(["-c", f"{key}={'false' if key.endswith('.required') else ''}"])
        return overrides

    def run(self, *args: str, allow_failure: bool = False) -> bytes:
        return self._run(*self._filter_overrides(), *args, allow_failure=allow_failure)

    def run_page(self, *args: str, offset: int, limit: int) -> tuple[bytes, bool]:
        code, stdout, stderr, truncated = self._capture(
            *self._filter_overrides(), *args, offset=offset, limit=limit,
        )
        if (code and not truncated) or (truncated and stderr):
            raise HTTPException(400, "Git operation failed. Check repository access and available disk space.")
        return stdout, truncated
