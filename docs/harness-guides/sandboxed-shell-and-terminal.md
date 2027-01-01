# Sandboxed Shell & Terminal — Master Guide

> Single source of truth for **General Shell Execution, Persistent PTYs, Process Management & OS Sandboxing** in `building-agent-harness`.

---

## Quick Status Overview

| Capability | Codebase Status | Primary Files |
| :--- | :--- | :--- |
| Allowlisted Check Runner (`run_check`) | Implemented (unexposed) | `src/harness/tools/run_check.py` |
| Interactive Terminal API | Implemented | `src/harness/api/routes/terminal.py`, `src/harness/process.py` |
| Sandboxed Skill Script Design | Design Only | `src/harness/skills/SANDBOXED_EXECUTION.md` |
| General Sandboxed `bash` / `shell` Tool | Pending | — |
| OS Sandbox Backends (Seatbelt / Landlock / Container) | Pending | — |
| Persistent Shell Session (cwd/env) & Background Jobs | Pending | — |

---

## 1. Core Mental Model

Allowlists (`run_check`) are **not** sandboxes. A production coding agent needs to run arbitrary build commands, test suites, package managers, and skill scripts—while ensuring a buggy or prompt-injected command cannot:
- Read `~/.ssh`, `~/.aws`, or API keys from ambient environment variables,
- Exfiltrate repo secrets over the network,
- Modify files outside the workspace, or
- Hang forever or fork-bomb the host.

---

## 2. What Is Implemented Today

- **`run_check` (`src/harness/tools/run_check.py`):** Runs host-configured commands with reduced environment, timeout, and output caps (not a security sandbox).
- **Terminal Route (`src/harness/api/routes/terminal.py`):** Backend terminal/process support for the UI.
- **5-Layer Sandbox Spec (`src/harness/skills/SANDBOXED_EXECUTION.md`):** Architecture for `run_skill_script` covering path jailing, `ToolApprovalPolicy`, env/process hardening, OS/container isolation, and safe interpreter dispatch.

---

## 3. What Is Missing vs. Codex & Claude Code

1. **OS-Level Sandbox (`SandboxRunner`):**
   - macOS `sandbox-exec` (Seatbelt) / Linux `bwrap` or Landlock+seccomp / Docker fallback with workspace-only write access and default-deny network.
2. **General `shell` / `bash` Tool:**
   - Exposing a controlled command execution tool to the agent (routed through `ToolApprovalPolicy` when outside safe read-only commands or when sandboxed network/write escalation is requested).
3. **Persistent Shell State & Background Processes:**
   - Preserving `cwd` / virtualenv across commands, streaming live stdout/stderr to the UI, and managing background processes (e.g., starting a dev server, reading logs, and cleaning up process groups on exit).

---

## 4. Key Interview Questions

1. *"Why is a command allowlist + stripped `os.environ` still not a sandbox?"*
2. *"How do you enforce a timeout on a subprocess that spawns child processes without leaving orphan daemons behind?"* (`start_new_session=True` + `os.killpg`).
3. *"How do Codex and Claude Code balance frictionless read-only commands (`ls`, `pytest`, `git status`) with risky mutations or network access?"*

---

## 5. Next Implementation Milestones

- [ ] Implement `SandboxPolicy` and `SandboxRunner` (macOS Seatbelt + Linux `bwrap`/unsandboxed-with-approval fallback) per `src/harness/skills/SANDBOXED_EXECUTION.md`.
- [ ] Add `run_skill_script` and a sandboxed `shell` tool wired to `ToolApprovalPolicy`.
- [ ] Add background job tracking with process-group cleanup on session/app shutdown.
