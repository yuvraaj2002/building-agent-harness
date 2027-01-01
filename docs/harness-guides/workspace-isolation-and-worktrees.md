# Workspace Isolation, Git Worktrees & Safe Rollback — Master Guide

> Single source of truth for **Workspace Boundaries, Git Worktrees, Turn Checkpoints & Undo/Rewind** in `building-agent-harness`.

---

## Quick Status Overview

| Capability | Codebase Status | Primary Files |
| :--- | :--- | :--- |
| Workspace Registration & App-Data Isolation | Implemented | `src/harness/workspaces/`, `src/harness/api/routes/workspaces.py` |
| Symlink-Safe Path Resolution | Implemented | `src/harness/workspaces/paths.py` |
| Git Inspection & Diff Tools | Implemented | `src/harness/tools/git_*.py` |
| Unified-Diff Patching (`apply_patch`) | Implemented | `src/harness/tools/apply_patch.py` |
| Per-Task / Per-Subagent Git Worktrees | Pending | — |
| Turn-Level File Checkpoints & `/rewind` | Pending | — |
| Multi-Root Workspace Support | Pending | — |

---

## 1. Core Mental Model

A coding agent edits real files on disk. Without isolation and checkpoints, a bad multi-file refactor leaves the user's working tree tangled with their own uncommitted work. Production harnesses solve this at two levels:
- **Isolation:** Run risky or parallel tasks in a **Git worktree** so the user's active checkout stays untouched.
- **Reversibility:** Snapshot touched files (or git tree-ish state) before each turn/edit so the user can **rewind** both conversation state and disk state together.

---

## 2. What Is Implemented Today

- **Workspace Registry & Safety (`src/harness/workspaces/`):** Validates workspace roots, detects Git status/branch/worktree metadata, and jails all file reads/writes inside the workspace (`paths.py`).
- **Atomic Patching (`src/harness/tools/apply_patch.py`):** Applies unified diffs with validation instead of blind whole-file overwrites.
- **Git Read Tools (`git_status`, `git_diff`, `git_log`, `git_show`):** Give the agent paginated, bounded visibility into repo state.

---

## 3. What Is Missing vs. Codex & Claude Code

1. **Managed Git Worktrees:**
   - Creating an isolated worktree per autonomous task or subagent, tracking its base branch, and providing clean merge/cherry-pick/discard flows back to the main checkout.
2. **Turn-Level Checkpointing & Rewind:**
   - Recording pre-edit file snapshots (or lightweight git object refs without polluting `HEAD`/index) before edits so users can roll back a single turn's changes cleanly.
3. **Dirty-Tree & Conflict Guardrails:**
   - Warning or isolating when the user has uncommitted changes before an autonomous edit run starts, and handling external file edits made by the user mid-session.

---

## 4. Key Interview Questions

1. *"How do you implement `/rewind` (undoing the last 2 agent turns on disk) without running `git reset --hard` and destroying the user's own uncommitted work?"*
2. *"Why are Git worktrees preferred over full `git clone` for parallel coding agents, and what shared-state traps do worktrees still have?"*

---

## 5. Next Implementation Milestones

- [ ] Add a `CheckpointStore` in app-data that snapshots pre-edit file contents keyed by `(session_id, turn_id)`.
- [ ] Add `WorktreeManager` in `src/harness/workspaces/git.py` for isolated task/subagent execution.
- [ ] Expose turn rollback in the session API and UI.
