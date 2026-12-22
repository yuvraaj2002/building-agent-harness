import os
import shutil
import stat
import subprocess
import tempfile
import unicodedata
from collections.abc import Callable
from pathlib import Path
from threading import Lock

from harness.tools.tool_limits import ToolLimits
from harness.types.tool_result import ToolError
from harness.workspaces.paths import Workspace

MAX_PATCH_BYTES = ToolLimits.PATCH_MAX_BYTES
MAX_TARGETS = ToolLimits.PATCH_MAX_TARGETS
MAX_TARGET_BYTES = ToolLimits.PATCH_MAX_TARGET_BYTES
_STAGE_PREFIX = ".harness-patch-"

APPLY_PATCH_PARAMETERS: dict[str, object] = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "patch": {
            "type": "string",
            "minLength": 1,
            "maxLength": MAX_PATCH_BYTES,
            "description": (
                "Unified text diff with a/ and b/ workspace-relative paths and hunk line counts. "
                "Use /dev/null in the old header to create a file or the new header to delete one. "
                "Creates, edits and deletes regular files only. Include the expected surrounding "
                f"lines. Maximum {MAX_PATCH_BYTES:,} UTF-8 bytes and {MAX_TARGETS} files per patch."
            ),
        },
    },
    "required": ["patch"],
}


class _RollbackError(ToolError):
    """Publication failed and the staging directory is needed for recovery."""


def make_apply_patch(workspace: Path) -> Callable[..., dict[str, object]]:
    workspace_paths = Workspace(workspace)
    root = workspace_paths.root
    lock = Lock()

    def apply_patch(patch: str) -> dict[str, object]:
        data = patch.encode("utf-8")
        if not 0 < len(data) <= MAX_PATCH_BYTES or b"\x00" in data:
            raise ToolError("invalid_arguments", "patch must be nonempty UTF-8 text within the byte cap")
        if shutil.which("git") is None:
            raise ToolError("dependency_missing", "git executable not found on PATH")

        # A private staging directory on the same volume allows atomic file replacement.
        with lock:
            area = Path(tempfile.mkdtemp(prefix=_STAGE_PREFIX, dir=root))
            keep_backups = False
            try:
                staged = area / "staged"
                staged.mkdir()
                paths = _patch_paths(staged, data)
                originals = _stage_targets(workspace_paths, area, paths)
                _git_apply(staged, data)
                _publish(workspace_paths, area, originals)
            except _RollbackError:
                keep_backups = True
                raise
            finally:
                if not keep_backups:
                    shutil.rmtree(area, ignore_errors=True)

        return {"paths": [path.as_posix() for path in paths]}

    return apply_patch


def _git_apply(staged: Path, data: bytes, *options: str) -> bytes:
    env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
    env.update(
        GIT_CONFIG_NOSYSTEM="1",
        GIT_CONFIG_GLOBAL=os.devnull,
        GIT_CEILING_DIRECTORIES=str(staged.parent),
    )
    result = subprocess.run(
        ["git", "apply", "--no-index", "--whitespace=nowarn", *options, "-"],
        cwd=staged, env=env, input=data, capture_output=True,
        timeout=ToolLimits.PATCH_TIMEOUT_SECONDS, check=False,
    )
    if result.returncode != 0:
        detail = result.stderr[:ToolLimits.PATCH_ERROR_BYTES].decode("utf-8", errors="replace").strip()
        raise ToolError("command_failed", detail or "Git rejected the patch")
    return result.stdout


def _patch_paths(staged: Path, data: bytes) -> list[Path]:
    # Inspect Git's parsed paths in the staging directory so quoted filenames and
    # traditional unified diffs follow the exact same rules as the applicator.
    unsupported = (
        b"GIT binary patch", b"Binary files ", b"rename from ", b"rename to ",
        b"copy from ", b"copy to ", b"old mode ", b"new mode ",
    )
    lines = data.split(b"\n")
    if any(line.startswith(unsupported) for line in lines):
        raise ToolError("invalid_arguments", "binary patches, renames, copies and mode changes are unsupported")
    for line in lines:
        if line.startswith(b"new file mode ") and line != b"new file mode 100644":
            raise ToolError("invalid_arguments", "new files must be regular and non-executable")
        if (
            line.startswith(b"deleted file mode ")
            and line not in (b"deleted file mode 100644", b"deleted file mode 100755")
        ):
            raise ToolError("invalid_arguments", "deleted files must be regular files")
    stats = _git_apply(staged, data, "--numstat", "-z")
    entries = stats.rstrip(b"\x00").split(b"\x00") if stats else []
    if not 1 <= len(entries) <= MAX_TARGETS:
        raise ToolError("invalid_arguments", f"patch must target between 1 and {MAX_TARGETS} files")

    paths: list[Path] = []
    seen: set[str] = set()
    for entry in entries:
        added, removed, raw_path = entry.split(b"\t", 2)
        if not added.isdigit() or not removed.isdigit() or not 1 <= len(raw_path) <= 512:
            raise ToolError("invalid_arguments", "patch must target text files with paths up to 512 bytes")

        name = raw_path.decode("utf-8")
        parts = name.split("/")
        # GIT and common filesystem aliases are private, including aliases on
        # case-insensitive volumes and names containing invisible format marks.
        normalized = [
            "".join(c for c in unicodedata.normalize("NFKC", part) if unicodedata.category(c) != "Cf")
            .casefold().rstrip(" .")
            for part in parts
        ]
        if any(
            part in ("", ".", "..") or folded in ("", ".git")
            or folded.startswith(_STAGE_PREFIX)
            or any(c in '<>:"\\|?*' or ord(c) < 32 for c in part)
            for part, folded in zip(parts, normalized, strict=True)
        ):
            raise ToolError("path_outside_workspace", f"unsafe patch path: {name}")
        key = "/".join(normalized)
        if key in seen:
            raise ToolError("invalid_arguments", f"duplicate patch path: {name}")
        seen.add(key)
        paths.append(Path(name))
    return paths


def _stage_targets(workspace: Workspace, area: Path, paths: list[Path]) -> dict[Path, int | None]:
    originals: dict[Path, int | None] = {}
    for path in paths:
        target = _checked_target(workspace, path)
        try:
            metadata = target.lstat()
        except FileNotFoundError:
            originals[path] = None
            continue
        if not stat.S_ISREG(metadata.st_mode):
            raise ToolError("wrong_path_type", f"patch target is not a regular file: {path}")
        if metadata.st_size > MAX_TARGET_BYTES:
            raise ToolError("invalid_arguments", f"patch target exceeds {MAX_TARGET_BYTES} bytes: {path}")
        mode = stat.S_IMODE(metadata.st_mode)
        if mode & 0o7000:
            raise ToolError("invalid_arguments", f"unsupported special permission bits on target: {path}")
        with target.open("rb") as stream:
            content = stream.read(MAX_TARGET_BYTES + 1)
        if len(content) > MAX_TARGET_BYTES or b"\x00" in content:
            raise ToolError("invalid_arguments", f"patch target must be small enough and contain text: {path}")

        content.decode("utf-8")
        originals[path] = mode
        for subtree in ("original", "staged"):
            copy = area / subtree / path
            copy.parent.mkdir(parents=True, exist_ok=True)
            copy.write_bytes(content)
            copy.chmod(mode)
    return originals


def _checked_target(workspace: Workspace, path: Path) -> Path:
    root = workspace.root
    target = root / path
    workspace.resolve(path.as_posix())
    for component in (target, *target.parents):
        if component == root:
            break
        if component.is_symlink():
            raise ToolError("path_outside_workspace", f"symlinks are unsupported patch targets: {path}")
    return target


def _publish(workspace: Workspace, area: Path, originals: dict[Path, int | None]) -> None:
    root = workspace.root
    staged = area / "staged"
    # Check the prepared result and verify that the live files still match the
    # inputs before any workspace file is changed.
    for path, mode in originals.items():
        target = _checked_target(workspace, path)
        updated = staged / path
        if updated.is_symlink() or (updated.exists() and not updated.is_file()):
            raise ToolError("wrong_path_type", f"patch result is not a regular file: {path}")
        if mode is None and not updated.is_file():
            raise ToolError("command_failed", f"patch did not create expected file: {path}")
        if updated.is_file():
            updated_metadata = updated.stat()
            if updated_metadata.st_size > MAX_TARGET_BYTES:
                raise ToolError("invalid_arguments", f"patch result exceeds {MAX_TARGET_BYTES} bytes: {path}")
            new_mode = stat.S_IMODE(updated_metadata.st_mode)
            if mode is None and new_mode & 0o111:
                raise ToolError("invalid_arguments", f"adding executable files is unsupported: {path}")
            if mode is not None:
                updated.chmod(mode)
        try:
            metadata = target.lstat()
        except FileNotFoundError:
            if mode is not None:
                raise ToolError("command_failed", f"patch target changed during validation: {path}") from None
        else:
            if (
                mode is None
                or not stat.S_ISREG(metadata.st_mode)
                or stat.S_IMODE(metadata.st_mode) != mode
                or metadata.st_size > MAX_TARGET_BYTES
            ):
                raise ToolError("command_failed", f"patch target changed during validation: {path}")
            with target.open("rb") as stream:
                if stream.read(MAX_TARGET_BYTES + 1) != (area / "original" / path).read_bytes():
                    raise ToolError("command_failed", f"patch target changed during validation: {path}")

    published: list[Path] = []
    created_dirs: list[Path] = []
    try:
        for path in originals:
            target = _checked_target(workspace, path)
            updated = staged / path
            if updated.is_file():
                missing = []
                directory = target.parent
                while directory != root and not directory.exists():
                    missing.append(directory)
                    directory = directory.parent
                for directory in reversed(missing):
                    directory.mkdir()
                    created_dirs.append(directory)
                updated.replace(target)
            elif originals[path] is not None:
                target.unlink()
            published.append(path)
    except (OSError, ToolError) as exc:
        try:
            for path in reversed(published):
                target = _checked_target(workspace, path)
                if originals[path] is None:
                    target.unlink(missing_ok=True)
                else:
                    (area / "original" / path).replace(target)
            for directory in reversed(created_dirs):
                directory.rmdir()
        except (OSError, ToolError) as rollback_error:
            # Retain the originals for restoration if the filesystem rejects rollback.
            raise _RollbackError(
                "io_error", f"patch failed and rollback was incomplete; backups: {area.name}/original",
            ) from rollback_error
        raise ToolError("io_error", "patch could not be written; workspace changes were rolled back") from exc
