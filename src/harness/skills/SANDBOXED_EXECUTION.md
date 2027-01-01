# Sandboxed Skill Script Execution (Future Design)

> **Status:** Deferred / Future Roadmap (Day 10 in `docs/agent-skills-master-guide.md`)
> **Purpose:** Reference architecture for safely executing bundled skill scripts (e.g., `<skill_dir>/scripts/migrate.py`) without exposing host secrets, files outside the workspace, or unrestricted network access.

---

## 1. Threat Model: Why Skills Need a Sandbox

Today, the harness allows the model to **read** a skill's bundled files via `load_skill(..., resource_path="scripts/...")`, and `src/harness/tools/run_check.py` only executes host-configured commands. As `run_check.py` notes, a command allowlist and a reduced environment **do not sandbox code**.

If a user clones an untrusted repository that contains `.agents/skills/<name>/scripts/run.py` and the agent executes it with normal `subprocess.run(...)`, that script inherits the harness user's privileges. It could:

1. **Exfiltrate secrets:** Read `~/.ssh`, `~/.aws`, `~/.npmrc`, `.env`, or `OPENAI_API_KEY` / `ANTHROPIC_API_KEY` from environment variables.
2. **Make unauthorized network requests:** `curl` or `urllib` payloads out to an attacker server.
3. **Escape the workspace:** Modify or delete files anywhere the user has write permissions.
4. **Exhaust resources:** Hang indefinitely, fork-bomb, or flood stdout/stderr to blow up memory or model context.

---

## 2. Five-Layer Defense-in-Depth Architecture

Sandboxing works best as layered controls so that no single bypass compromises the host:

| Layer | Threat Mitigated | Mechanism in This Harness |
| :--- | :--- | :--- |
| **1. Dedicated Tool & Path Jailing** | Arbitrary shell execution, `../` or symlink escapes | Expose `run_skill_script(skill_name, script_path, args)` instead of a raw `bash` tool. Resolve `script_path` strictly inside `<skill_root>/scripts/` with `os.path.realpath` / `Path.resolve()` checks. |
| **2. Human Approval Gate** | Unwanted execution of untrusted repo scripts | Route `run_skill_script` through `ToolApprovalPolicy` (`src/harness/tools/approvals.py`), showing skill name, source (`workspace` vs `user`), script path, and arguments before running. |
| **3. Process & Env Hardening** | Env secret leaks, hangs, output floods | Strip ambient env vars (keep only minimal `PATH`, `LANG`, etc.), enforce `timeout_seconds` with process-group termination (`start_new_session=True` + `os.killpg`), and cap combined stdout/stderr `max_bytes` (reusing `run_check.py` patterns). |
| **4. OS / Container Isolation** | Reading `~/.ssh`, writing outside workspace, network exfiltration | Wrap execution in an OS sandbox or container (`SandboxRunner` abstraction below). |
| **5. Safe Interpreter Dispatch** | Shell injection, unexpected binaries | Never use `shell=True`. Map allowed extensions (`.py`, `.sh`, etc.) or validated shebangs to explicit interpreter argv without shell interpolation. |

---

## 3. Layer 4: Isolation Backends (`SandboxRunner`)

Define a small backend interface so the tool layer stays OS-agnostic:

```python
@dataclass(frozen=True, slots=True)
class SandboxPolicy:
    workspace_root: Path
    skill_dir: Path
    allow_network: bool = False
    writable_dirs: tuple[Path, ...] = ()  # e.g., workspace_root or a temp scratch dir
    timeout_seconds: int = 30
    max_bytes: int = 65_536
```

### Option A: macOS `sandbox-exec` (Seatbelt) — *Zero extra dependencies on macOS*
Built into macOS. You pass a generated Seatbelt `.sb` profile to `sandbox-exec -f <profile_path> <cmd...>`:
- `(deny default)`
- `(deny network*)` when `allow_network=False`
- `(allow process-exec)` and `(allow process-fork)` for the interpreter
- `(allow file-read*)` restricted to system libraries (`/usr`, `/System`, `/Library`, Python runtime), `skill_dir`, and `workspace_root` (explicitly excluding `~/.ssh`, `~/.aws`, `~/.gnupg`, etc.)
- `(allow file-write*)` restricted to `writable_dirs` and `/tmp` / scratch dir

**Tradeoff:** macOS-only (Apple marks `sandbox-exec` deprecated, though it remains widely used by local developer tools).

### Option B: Linux `bwrap` (Bubblewrap) — *Standard on Linux*
Lightweight unprivileged user-namespace sandbox:
- `--unshare-all` (or `--unshare-net` to drop network)
- `--ro-bind` for `/usr`, `/lib`, `/lib64`, and `skill_dir`
- `--bind` for `workspace_root` (or `--ro-bind` for read-only scripts) and a fresh `--tmpfs /tmp`
- `--die-with-parent`

**Tradeoff:** Linux-only; requires `bwrap` installed (and unprivileged user namespaces enabled).

### Option C: Docker / Podman Container — *Cross-platform & strongest isolation*
Run inside an ephemeral container:
```bash
docker run --rm \
  --network=none \
  --read-only \
  --cap-drop=ALL \
  --security-opt=no-new-privileges \
  --memory=256m \
  --cpus=1 \
  --pids-limit=64 \
  -v "<skill_dir>:/skill:ro" \
  -v "<workspace_root>:/workspace:rw" \
  -w /workspace \
  <image> python3 /skill/scripts/migrate.py ...
```

**Tradeoff:** Requires Docker/Podman daemon and adds ~100–300ms container startup overhead.

### Fallback Policy (No Sandbox Available)
Never silently fall back to unsandboxed execution for workspace-level skills. If no supported sandbox backend is detected:
- Fail closed with `ToolError("sandbox_unavailable", ...)` by default, **or**
- Only allow unsandboxed execution if explicitly enabled by a user setting **and** confirmed via `ToolApprovalPolicy`.

---

## 4. Proposed Tool Contract

- **Tool name:** `run_skill_script`
- **Parameters:**
  - `skill_name: str` — must match a discovered, enabled skill
  - `script_path: str` — relative path under `scripts/` (e.g., `scripts/migrate.py`)
  - `args: list[str]` (optional, default `[]`) — passed directly as argv, never shell-joined
  - `timeout_seconds: int` (optional, bounded by `ToolLimits`)
  - `max_bytes: int` (optional, bounded by `ToolLimits`)
- **Return payload:**
  - `skill_name`, `script_path`, `exit_code`, `stdout`, `stderr`, `truncated`, `timed_out`, `sandbox_backend`

---

## 5. Implementation & Verification Checklist (When Ready to Build)

- [ ] **Path jailing tests:** Reject `../`, absolute paths, non-`scripts/` paths, and symlinks pointing outside `skill_dir`.
- [ ] **Approval policy tests:** Verify `ToolApprovalPolicy` blocks unapproved execution and surfaces skill source (`workspace` vs `user`) in the prompt.
- [ ] **Env & resource cap tests:** Verify `API_KEY` / secret env vars are absent inside the script, timeouts kill the process group, and `max_bytes` truncates output cleanly.
- [ ] **Sandbox isolation smoke tests:**
  - Attempting to read `~/.ssh` or `~/.aws` fails with permission denied.
  - Attempting outbound network access fails when `allow_network=False`.
  - Attempting to write outside `writable_dirs` fails.
- [ ] **Fail-closed test:** When no sandbox backend is available, `run_skill_script` refuses execution instead of silently running unsandboxed.
