"""Inspect and act on a workspace's host environment and Git state."""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
import functools
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys

from fastapi import HTTPException

from harness.process import capture_bounded
from harness.tools.tool_limits import ToolLimits
from harness.workspaces.git import GitClient

MAX_BRANCHES = 50
GIT_ACTION_TIMEOUT_SECONDS = 30.0
MAX_ERROR_CHARS = 1_000


@dataclass(frozen=True)
class _EditorSpec:
    id: str
    label: str
    cli: str
    macos_app: str


_EDITORS: tuple[_EditorSpec, ...] = (
    _EditorSpec(id="vscode", label="VS Code", cli="code", macos_app="Visual Studio Code.app"),
    _EditorSpec(id="cursor", label="Cursor", cli="cursor", macos_app="Cursor.app"),
    _EditorSpec(id="zed", label="Zed", cli="zed", macos_app="Zed.app"),
    _EditorSpec(id="windsurf", label="Windsurf", cli="windsurf", macos_app="Windsurf.app"),
)
_EDITORS_BY_ID = {spec.id: spec for spec in _EDITORS}


def _empty_git_status() -> dict:
    return {
        "is_git_repo": False,
        "branch": None,
        "detached": False,
        "upstream": None,
        "branches": [],
        "ahead": 0,
        "behind": 0,
        "changed_files": 0,
        "insertions": 0,
        "deletions": 0,
        "has_uncommitted_changes": False,
    }


def _concise_error(stderr: str, stdout: str, fallback: str) -> str:
    text = stderr.strip() or stdout.strip() or fallback
    if len(text) > MAX_ERROR_CHARS:
        return f"{text[: MAX_ERROR_CHARS - 3]}..."
    return text


def _run_git_command(workspace_path: Path, *args: str) -> tuple[int, str, str]:
    """Run a bounded git subprocess preserving SSH and credential-helper env."""
    argv = [
        "env",
        "GIT_TERMINAL_PROMPT=0",
        "git",
        "-C",
        str(workspace_path),
        *args,
    ]
    try:
        code, stdout, stderr, _ = capture_bounded(
            argv,
            ToolLimits.GIT_CLIENT_MAX_BYTES,
            GIT_ACTION_TIMEOUT_SECONDS,
        )
    except FileNotFoundError:
        raise HTTPException(503, "Git is unavailable.") from None
    except subprocess.TimeoutExpired:
        raise HTTPException(408, "Git operation timed out.") from None
    return (
        code,
        stdout.decode("utf-8", errors="replace"),
        stderr.decode("utf-8", errors="replace"),
    )


def _run_readonly_git(workspace_path: Path, *args: str) -> tuple[int, bytes]:
    """Run a bounded read-only git subprocess without filter-config overhead."""
    argv = [
        "env",
        *[f"-u{key}" for key in os.environ if key.startswith("GIT_")],
        "GIT_NO_LAZY_FETCH=1",
        "GIT_TERMINAL_PROMPT=0",
        "git",
        "--no-optional-locks",
        "-c", "core.hooksPath=/dev/null",
        "-c", "core.fsmonitor=false",
        "-c", "submodule.recurse=false",
        "-C", str(workspace_path),
        *args,
    ]
    try:
        code, stdout, _, truncated = capture_bounded(
            argv,
            ToolLimits.GIT_CLIENT_MAX_BYTES,
            ToolLimits.GIT_TIMEOUT_SECONDS,
        )
    except FileNotFoundError:
        raise HTTPException(503, "Git is unavailable.") from None
    except subprocess.TimeoutExpired:
        raise HTTPException(408, "Git operation timed out.") from None
    if truncated:
        raise HTTPException(413, "Git output exceeds the output limit.")
    return code, stdout


@functools.lru_cache(maxsize=1)
def _macos_computer_name() -> str | None:
    """Read and cache the macOS ComputerName once per server process."""
    try:
        result = subprocess.run(
            ["scutil", "--get", "ComputerName"],
            capture_output=True,
            text=True,
            timeout=1,
        )
        name = result.stdout.strip()
        if result.returncode == 0 and name:
            return name
    except (OSError, subprocess.SubprocessError):
        pass
    return None


def get_machine_name() -> str:
    """Return a human-readable name for the host machine."""
    if sys.platform == "darwin":
        return _macos_computer_name() or socket.gethostname().removesuffix(".local")
    return socket.gethostname()


def _macos_app_exists(app_name: str) -> bool:
    return sys.platform == "darwin" and (Path("/Applications") / app_name).is_dir()


def detect_editors() -> list[dict[str, str]]:
    """Detect supported local editors in canonical display order."""
    available: list[dict[str, str]] = []
    for spec in _EDITORS:
        if shutil.which(spec.cli) or _macos_app_exists(spec.macos_app):
            available.append({"id": spec.id, "label": spec.label})
    return available


def open_workspace_target(workspace_path: Path, target: str) -> None:
    """Open the workspace directory in the system file manager or an installed editor."""
    if target == "finder":
        if sys.platform == "darwin":
            argv = ["open", str(workspace_path)]
        elif sys.platform == "win32":
            argv = ["explorer", str(workspace_path)]
        else:
            argv = ["xdg-open", str(workspace_path)]
    else:
        spec = _EDITORS_BY_ID.get(target)
        if spec is None:
            raise HTTPException(400, f"Unsupported target: {target}.")
        cli_path = shutil.which(spec.cli)
        if cli_path:
            argv = [cli_path, str(workspace_path)]
        elif _macos_app_exists(spec.macos_app):
            argv = ["open", "-a", spec.macos_app, str(workspace_path)]
        else:
            raise HTTPException(400, f"{spec.label} is not available.")

    try:
        subprocess.Popen(
            argv,
            start_new_session=True,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except OSError as exc:
        raise HTTPException(400, f"Could not open target '{target}': {exc}") from None


def _parse_numstat(output: bytes) -> tuple[int, int]:
    insertions = 0
    deletions = 0
    for line in output.decode("utf-8", errors="replace").splitlines():
        parts = line.split("\t", 2)
        if len(parts) < 3:
            continue
        added, deleted, _ = parts
        if added.isdigit():
            insertions += int(added)
        if deleted.isdigit():
            deletions += int(deleted)
    return insertions, deletions


def _parse_status_porcelain_v2(output: bytes) -> dict:
    has_head = False
    oid: str | None = None
    branch: str | None = None
    detached = False
    upstream: str | None = None
    ahead = 0
    behind = 0
    changed_files = 0

    tokens = output.split(b"\x00")
    i = 0
    while i < len(tokens):
        token = tokens[i]
        i += 1
        if not token:
            continue
        if token.startswith(b"# "):
            line = token.decode("utf-8", errors="replace")
            if line.startswith("# branch.oid "):
                raw_oid = line[len("# branch.oid "):].strip()
                if raw_oid == "(initial)":
                    has_head = False
                    oid = None
                elif raw_oid:
                    has_head = True
                    oid = raw_oid
            elif line.startswith("# branch.head "):
                raw_head = line[len("# branch.head "):].strip()
                if raw_head == "(detached)":
                    detached = True
                elif raw_head:
                    branch = raw_head
            elif line.startswith("# branch.upstream "):
                upstream = line[len("# branch.upstream "):].strip() or None
            elif line.startswith("# branch.ab "):
                ab_parts = line[len("# branch.ab "):].strip().split()
                if (
                    len(ab_parts) == 2
                    and ab_parts[0].startswith("+")
                    and ab_parts[1].startswith("-")
                ):
                    try:
                        ahead = int(ab_parts[0][1:])
                        behind = int(ab_parts[1][1:])
                    except ValueError:
                        ahead = 0
                        behind = 0
        elif token.startswith(b"2 "):
            changed_files += 1
            # Rename/copy records are followed by an extra NUL-terminated original path.
            i += 1
        elif token.startswith((b"1 ", b"u ", b"? ")):
            changed_files += 1

    if detached:
        branch = oid[:7] if (has_head and oid) else None

    return {
        "has_head": has_head,
        "branch": branch,
        "detached": detached,
        "upstream": upstream,
        "ahead": ahead,
        "behind": behind,
        "changed_files": changed_files,
    }


def inspect_git(workspace_path: Path) -> dict:
    """Inspect branch, tracking, ahead/behind, and diff summary for a workspace."""
    with ThreadPoolExecutor(max_workers=3) as executor:
        status_future = executor.submit(
            _run_readonly_git,
            workspace_path,
            "status", "--porcelain=v2", "--branch", "-z",
            "--untracked-files=all", "--ignore-submodules=dirty", "--", ".",
        )
        branches_future = executor.submit(
            _run_readonly_git,
            workspace_path,
            "for-each-ref", "--sort=-committerdate",
            f"--count={MAX_BRANCHES}", "--format=%(refname:short)", "refs/heads",
        )
        diff_future = executor.submit(
            _run_readonly_git,
            workspace_path,
            "--literal-pathspecs", "diff", "--numstat",
            "--no-ext-diff", "--no-textconv", "HEAD", "--", ".",
        )

        status_code, status_out = status_future.result()
        if status_code != 0:
            return _empty_git_status()

        status = _parse_status_porcelain_v2(status_out)
        if status["has_head"]:
            diff_code, diff_out = diff_future.result()
        else:
            diff_code, diff_out = _run_readonly_git(
                workspace_path,
                "--literal-pathspecs", "diff", "--numstat",
                "--no-ext-diff", "--no-textconv", "--cached", "--", ".",
            )
        branches_code, branches_out = branches_future.result()

    branches = (
        [
            line.strip()
            for line in branches_out.decode("utf-8", errors="replace").splitlines()
            if line.strip()
        ][:MAX_BRANCHES]
        if branches_code == 0
        else []
    )
    insertions, deletions = _parse_numstat(diff_out) if diff_code == 0 else (0, 0)
    changed_files = status["changed_files"]

    return {
        "is_git_repo": True,
        "branch": status["branch"],
        "detached": status["detached"],
        "upstream": status["upstream"],
        "branches": branches,
        "ahead": status["ahead"],
        "behind": status["behind"],
        "changed_files": changed_files,
        "insertions": insertions,
        "deletions": deletions,
        "has_uncommitted_changes": changed_files > 0,
    }


def checkout_branch(workspace_path: Path, branch: str) -> dict:
    """Switch to an existing local branch and return refreshed Git status."""
    git = GitClient(workspace_path)
    if not git.is_work_tree():
        raise HTTPException(400, "Workspace is not a Git repository.")
    if not branch or branch.startswith("-") or "\x00" in branch:
        raise HTTPException(400, "Invalid branch name.")

    ref_code, _, _ = _run_git_command(
        workspace_path, "show-ref", "--verify", "--quiet", f"refs/heads/{branch}",
    )
    if ref_code != 0:
        raise HTTPException(400, f"Local branch '{branch}' does not exist.")

    code, stdout, stderr = _run_git_command(workspace_path, "switch", branch)
    if code != 0:
        raise HTTPException(400, _concise_error(stderr, stdout, "Failed to switch branch."))

    return inspect_git(workspace_path)


def commit_and_push(
    workspace_path: Path,
    *,
    message: str,
    stage_all: bool,
    push: bool,
) -> dict:
    """Commit uncommitted changes and/or push commits to the remote."""
    git = GitClient(workspace_path)
    if not git.is_work_tree():
        raise HTTPException(400, "Workspace is not a Git repository.")

    status = inspect_git(workspace_path)
    has_changes = bool(status["has_uncommitted_changes"])
    ahead = int(status["ahead"])
    detached = bool(status["detached"])
    branch = status["branch"]
    upstream = status["upstream"]

    if push and detached:
        raise HTTPException(400, "Cannot push from a detached HEAD.")

    committed = False
    commit_sha: str | None = None
    if has_changes:
        cleaned_message = message.strip()
        if not cleaned_message:
            raise HTTPException(400, "Commit message is required.")
        if stage_all:
            add_code, add_out, add_err = _run_git_command(workspace_path, "add", "-A")
            if add_code != 0:
                raise HTTPException(400, _concise_error(add_err, add_out, "Failed to stage changes."))
        commit_code, commit_out, commit_err = _run_git_command(
            workspace_path, "commit", "-m", cleaned_message,
        )
        if commit_code != 0:
            raise HTTPException(400, _concise_error(commit_err, commit_out, "Failed to commit changes."))
        sha_code, sha_out, _ = _run_git_command(workspace_path, "rev-parse", "--short", "HEAD")
        commit_sha = sha_out.strip() or None if sha_code == 0 else None
        committed = True
    elif not push or ahead == 0:
        raise HTTPException(400, "Nothing to commit or push.")

    pushed = False
    error: str | None = None
    if push:
        if upstream:
            push_args: tuple[str, ...] = ("push",)
        else:
            remote_code, _, _ = _run_git_command(workspace_path, "remote", "get-url", "origin")
            if remote_code == 0 and branch:
                push_args = ("push", "-u", "origin", branch)
            else:
                push_args = ("push",)
        try:
            push_code, push_out, push_err = _run_git_command(workspace_path, *push_args)
            if push_code == 0:
                pushed = True
            else:
                error = _concise_error(push_err, push_out, "Failed to push commits.")
        except HTTPException as exc:
            if committed and exc.status_code == 408:
                error = "Git push timed out."
            else:
                raise

    updated_git = inspect_git(workspace_path)
    return {
        "committed": committed,
        "pushed": pushed,
        "commit_sha": commit_sha,
        "branch": updated_git["branch"],
        "error": error,
        "git": updated_git,
    }
