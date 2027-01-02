"""OS-level sandboxing for bundled skill script execution."""

from abc import ABC, abstractmethod
from collections.abc import Sequence
from dataclasses import dataclass
import os
from pathlib import Path
import selectors
import shutil
import signal
import subprocess
import sys
import tempfile
import time

from harness.types.tool_result import ToolError

_SEATBELT_READ_SYSTEM_PATHS: tuple[str, ...] = (
    "/usr",
    "/System",
    "/Library",
    "/bin",
    "/sbin",
    "/opt",
    "/private/var/db",
    "/private/var/select",
    "/private/etc",
    "/etc",
    "/dev",
    "/private/tmp",
    "/tmp",
)

_SEATBELT_WRITE_SYSTEM_SUBPATHS: tuple[str, ...] = (
    "/tmp",
    "/private/tmp",
)

_SEATBELT_WRITE_SYSTEM_LITERALS: tuple[str, ...] = (
    "/dev/null",
    "/dev/zero",
)

_SEATBELT_DENY_HOME_RELPATHS: tuple[str, ...] = (
    ".ssh",
    ".aws",
    ".gnupg",
    ".npmrc",
)

_BWRAP_SYSTEM_RO_DIRS: tuple[str, ...] = (
    "/usr",
    "/lib",
    "/lib64",
    "/bin",
    "/sbin",
)


@dataclass(frozen=True, slots=True)
class SandboxPolicy:
    """Filesystem, network, and resource constraints for a sandboxed script."""

    workspace_root: Path
    skill_dir: Path
    allow_network: bool = False
    writable_dirs: tuple[Path, ...] = ()
    timeout_seconds: int = 30
    max_bytes: int = 65_536


@dataclass(frozen=True, slots=True)
class SandboxResult:
    """Outcome of running a command inside an OS sandbox."""

    exit_code: int | None
    stdout: str
    stderr: str
    truncated: bool
    timed_out: bool
    sandbox_backend: str


class SandboxRunner(ABC):
    """Abstract OS sandbox backend."""

    backend_name: str

    @classmethod
    @abstractmethod
    def is_available(cls) -> bool:
        """Return whether this sandbox backend can run on the current host."""

    @abstractmethod
    def run(
        self,
        argv: Sequence[str],
        policy: SandboxPolicy,
        *,
        cwd: Path | None = None,
    ) -> SandboxResult:
        """Execute ``argv`` under ``policy`` and return captured output."""


def build_sandbox_env(
    policy: SandboxPolicy,
    *,
    scratch_dir: Path | None = None,
) -> dict[str, str]:
    """Build a minimal, secret-free environment for sandboxed skill scripts."""
    path = os.pathsep.join(
        directory for directory in os.get_exec_path() if os.path.isabs(directory)
    ) or os.defpath
    return {
        "PATH": path,
        "LANG": "C.UTF-8",
        "LC_ALL": "C.UTF-8",
        "HOME": str(scratch_dir or policy.workspace_root),
        "TMPDIR": str(scratch_dir or "/tmp"),
    }


def _run_sandboxed_process(
    argv: Sequence[str],
    *,
    cwd: Path,
    env: dict[str, str],
    timeout_seconds: int,
    max_bytes: int,
    sandbox_backend: str,
) -> SandboxResult:
    """Run ``argv`` in a new process group with bounded output and timeout."""
    stdout = bytearray()
    stderr = bytearray()
    truncated = False
    timed_out = False
    exit_code: int | None = None
    deadline = time.monotonic() + timeout_seconds

    with subprocess.Popen(
        list(argv),
        cwd=cwd,
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        start_new_session=True,
    ) as process:
        try:
            assert process.stdout is not None
            assert process.stderr is not None
            with selectors.DefaultSelector() as selector:
                selector.register(process.stdout, selectors.EVENT_READ, stdout)
                selector.register(process.stderr, selectors.EVENT_READ, stderr)
                while selector.get_map():
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        raise subprocess.TimeoutExpired(argv, timeout_seconds)
                    for key, _ in selector.select(remaining):
                        chunk = os.read(key.fd, 8192)
                        if not chunk:
                            selector.unregister(key.fileobj)
                            continue
                        available = max(0, max_bytes - len(stdout) - len(stderr))
                        key.data.extend(chunk[:available])
                        truncated |= len(chunk) > available
                exit_code = process.wait(timeout=max(0, deadline - time.monotonic()))
        except subprocess.TimeoutExpired:
            timed_out = True
        finally:
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass

    return SandboxResult(
        exit_code=exit_code,
        stdout=stdout.decode("utf-8", errors="replace"),
        stderr=stderr.decode("utf-8", errors="replace"),
        truncated=truncated,
        timed_out=timed_out,
        sandbox_backend=sandbox_backend,
    )


def _quote_sbpl(path: str | Path) -> str:
    """Escape a path string for Seatbelt SBPL double-quoted literals."""
    escaped = str(path).replace("\\", "\\\\").replace('"', '\\"')
    return f'"{escaped}"'


def _expand_resolved_paths(paths: Sequence[str | Path]) -> list[str]:
    """Return deduplicated string paths including both raw and resolved forms."""
    seen: set[str] = set()
    expanded: list[str] = []
    for raw in paths:
        p = Path(raw)
        for candidate in (p, p.resolve()):
            text = str(candidate)
            if text not in seen:
                seen.add(text)
                expanded.append(text)
    return expanded


def _effective_writable_dirs(policy: SandboxPolicy) -> tuple[Path, ...]:
    """Return resolved writable directories, defaulting to workspace_root."""
    if policy.writable_dirs:
        return tuple(path.resolve() for path in policy.writable_dirs)
    return (policy.workspace_root.resolve(),)


def _build_seatbelt_profile(
    policy: SandboxPolicy,
    *,
    scratch_dir: Path,
) -> str:
    """Generate a macOS Seatbelt (.sb) profile for ``policy``."""
    home = Path.home()
    home_variants = {str(home), str(home.resolve())}

    runtime_paths: list[str | Path] = [
        *_SEATBELT_READ_SYSTEM_PATHS,
        Path(sys.executable).resolve().parent,
        Path(sys.prefix).resolve(),
        Path(sys.base_prefix).resolve(),
        policy.skill_dir,
        policy.workspace_root,
        *policy.writable_dirs,
        scratch_dir,
    ]
    read_subpaths = [
        path for path in _expand_resolved_paths(runtime_paths)
        if path not in home_variants
    ]

    write_targets: list[str | Path] = [
        *_SEATBELT_WRITE_SYSTEM_SUBPATHS,
        *(policy.writable_dirs if policy.writable_dirs else (policy.workspace_root,)),
        scratch_dir,
    ]
    write_subpaths = [
        path for path in _expand_resolved_paths(write_targets)
        if path not in home_variants
    ]

    deny_secret_paths = _expand_resolved_paths(
        [home / rel for rel in _SEATBELT_DENY_HOME_RELPATHS]
    )

    lines: list[str] = [
        "(version 1)",
        "(deny default)",
        "(allow network*)" if policy.allow_network else "(deny network*)",
        "(allow process-exec)",
        "(allow process-fork)",
        "(allow sysctl-read)",
        "(allow mach-lookup)",
        "(allow file-read-metadata)",
        '(allow file-read* (literal "/"))',
    ]

    for path in read_subpaths:
        lines.append(f"(allow file-read* (subpath {_quote_sbpl(path)}))")

    for path in deny_secret_paths:
        lines.append(f"(deny file-read* (subpath {_quote_sbpl(path)}))")
        lines.append(f"(deny file-read* (literal {_quote_sbpl(path)}))")

    for path in write_subpaths:
        lines.append(f"(allow file-write* (subpath {_quote_sbpl(path)}))")

    for literal in _SEATBELT_WRITE_SYSTEM_LITERALS:
        lines.append(f"(allow file-write* (literal {_quote_sbpl(literal)}))")

    return "\n".join(lines) + "\n"


class SeatbeltSandboxRunner(SandboxRunner):
    """macOS ``sandbox-exec`` (Seatbelt) sandbox runner."""

    backend_name = "seatbelt"

    @classmethod
    def is_available(cls) -> bool:
        return sys.platform == "darwin" and shutil.which("sandbox-exec") is not None

    def run(
        self,
        argv: Sequence[str],
        policy: SandboxPolicy,
        *,
        cwd: Path | None = None,
    ) -> SandboxResult:
        effective_cwd = (cwd or policy.workspace_root).resolve()
        profile_path: Path | None = None
        with tempfile.TemporaryDirectory(prefix="vire-sb-scratch-") as scratch_str:
            scratch_dir = Path(scratch_str).resolve()
            profile = _build_seatbelt_profile(policy, scratch_dir=scratch_dir)
            env = build_sandbox_env(policy, scratch_dir=scratch_dir)
            try:
                with tempfile.NamedTemporaryFile(
                    mode="w",
                    encoding="utf-8",
                    suffix=".sb",
                    prefix="vire-sb-profile-",
                    delete=False,
                ) as profile_file:
                    profile_file.write(profile)
                    profile_path = Path(profile_file.name)

                sandboxed_argv = ["sandbox-exec", "-f", str(profile_path), *argv]
                return _run_sandboxed_process(
                    sandboxed_argv,
                    cwd=effective_cwd,
                    env=env,
                    timeout_seconds=policy.timeout_seconds,
                    max_bytes=policy.max_bytes,
                    sandbox_backend=self.backend_name,
                )
            finally:
                if profile_path is not None:
                    try:
                        profile_path.unlink(missing_ok=True)
                    except OSError:
                        pass


class BubblewrapSandboxRunner(SandboxRunner):
    """Linux ``bwrap`` (Bubblewrap) sandbox runner."""

    backend_name = "bubblewrap"

    @classmethod
    def is_available(cls) -> bool:
        return sys.platform.startswith("linux") and shutil.which("bwrap") is not None

    def build_argv(
        self,
        argv: Sequence[str],
        policy: SandboxPolicy,
        *,
        cwd: Path | None = None,
    ) -> list[str]:
        """Build the ``bwrap`` command line for ``argv`` under ``policy``."""
        effective_cwd = (cwd or policy.workspace_root).resolve()
        workspace_resolved = policy.workspace_root.resolve()
        skill_resolved = policy.skill_dir.resolve()
        writable = _effective_writable_dirs(policy)

        cmd: list[str] = ["bwrap", "--unshare-all"]
        if policy.allow_network:
            cmd.append("--share-net")

        for system_dir in _BWRAP_SYSTEM_RO_DIRS:
            if Path(system_dir).exists():
                cmd.extend(["--ro-bind", system_dir, system_dir])

        cmd.extend(["--ro-bind", str(skill_resolved), str(skill_resolved)])

        for writable_dir in writable:
            cmd.extend(["--bind", str(writable_dir), str(writable_dir)])

        workspace_is_writable = any(
            workspace_resolved == w or workspace_resolved.is_relative_to(w)
            for w in writable
        )
        if not workspace_is_writable:
            cmd.extend(["--ro-bind", str(workspace_resolved), str(workspace_resolved)])

        cmd.extend([
            "--tmpfs", "/tmp",
            "--proc", "/proc",
            "--dev", "/dev",
            "--die-with-parent",
            "--chdir", str(effective_cwd),
            "--",
            *argv,
        ])
        return cmd

    def run(
        self,
        argv: Sequence[str],
        policy: SandboxPolicy,
        *,
        cwd: Path | None = None,
    ) -> SandboxResult:
        effective_cwd = (cwd or policy.workspace_root).resolve()
        with tempfile.TemporaryDirectory(prefix="vire-bwrap-scratch-") as scratch_str:
            scratch_dir = Path(scratch_str).resolve()
            env = build_sandbox_env(policy, scratch_dir=scratch_dir)
            sandboxed_argv = self.build_argv(argv, policy, cwd=effective_cwd)
            return _run_sandboxed_process(
                sandboxed_argv,
                cwd=effective_cwd,
                env=env,
                timeout_seconds=policy.timeout_seconds,
                max_bytes=policy.max_bytes,
                sandbox_backend=self.backend_name,
            )


def detect_sandbox_runner() -> SandboxRunner:
    """Return an available OS sandbox runner or fail closed with ``ToolError``."""
    if SeatbeltSandboxRunner.is_available():
        return SeatbeltSandboxRunner()
    if BubblewrapSandboxRunner.is_available():
        return BubblewrapSandboxRunner()
    raise ToolError("sandbox_unavailable", "no supported OS sandbox backend is available")
