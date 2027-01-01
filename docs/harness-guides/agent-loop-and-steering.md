# Agent Loop, Steering & Recovery — Master Guide

> Single source of truth for **Execution Loop, Mid-Run Steering, Plan Mode, Verification & Crash Recovery** in `building-agent-harness`.

---

## Quick Status Overview

| Capability | Codebase Status | Primary Files |
| :--- | :--- | :--- |
| Core ReAct / Tool-Call Loop | Implemented | `src/harness/runtime.py`, `src/harness/types/session.py` |
| Step & Wall-Clock Budgets | Implemented | `src/harness/settings/workspace.py`, `src/harness/runtime.py` |
| Mid-Run Steering & Cancellation | Implemented | `src/harness/api/routes/steering.py`, `src/harness/types/steer.py` |
| SSE Event Stream & Transcript Replay | Implemented | `src/harness/session_events/events.py`, `src/harness/session_events/replay.py` |
| Plan Mode (Read-Only Planning Gate) | Pending | — |
| Doom-Loop / Repeated-Failure Detection | Pending | — |
| Automatic Verification-Before-Finish Hooks | Pending | — |
| Crash-Safe Turn Resume & Partial Tool Recovery | Pending | — |

---

## 1. Core Mental Model

A coding agent harness is a **bounded state machine** around an LLM:
1. **Observe:** Assemble working context (`SYSTEM_PROMPT`, tool specs, `<available_skills>`, compaction summary, recent messages).
2. **Propose:** Stream model output (text + `tool_calls`).
3. **Authorize & Execute:** Validate arguments, check approval/permissions, run tool handlers, cap outputs.
4. **Steer or Terminate:** Inject mid-run user steering messages, enforce step/time budgets, or emit the final response.

---

## 2. What Is Implemented Today

- **Core Runtime Loop (`src/harness/runtime.py`):** Runs multi-step tool-calling turns with configurable max steps and time limits.
- **Mid-Run Steering (`src/harness/api/routes/steering.py`, `src/harness/types/steer.py`):** Allows a user to redirect or interrupt an active run without waiting for it to finish.
- **Durable Event Log (`src/harness/session_events/`):** Records append-only session events so the UI can replay or reconnect via SSE.

---

## 3. What Is Missing vs. Codex & Claude Code

1. **Plan Mode (Two-Phase Execution):**
   - A first-class read-only planning state where write/shell tools are stripped or blocked until the user approves the proposed plan.
2. **Doom-Loop & Thrashing Detection:**
   - Detecting when the model calls the exact same failing tool with identical arguments 3+ times, or oscillates between two edits without running checks, and injecting a corrective system steer or pausing for user input.
3. **Verification-Before-Finish (Stop Hooks):**
   - Before accepting a final assistant message after code edits, checking whether tests/linters were actually run on the latest diff (preventing "I fixed it" without verification).
4. **Crash-Safe Resume & Orphaned Tool-Call Repair:**
   - If a run crashes or is cancelled mid-turn after an assistant message emitted `tool_calls` without matching `tool` results, repairing the transcript on resume so the next provider call doesn't fail schema validation.

---

## 4. Key Interview Questions

1. *"How do you safely handle a user pressing Stop or sending a steering message while three parallel tool calls are already in flight?"*
2. *"Why does an agent get stuck in a 'doom loop' on a failing edit, and how should the harness break the loop without burning the whole step budget?"*
3. *"What breaks in the OpenAI/Anthropic message schema if a run crashes between emitting `tool_calls` and persisting `tool_result`, and how do you recover?"*

---

## 5. Next Implementation Milestones

- [ ] Add `PlanMode` policy preset (read-only tool snapshot + explicit plan-approval transition).
- [ ] Add a `LoopGuard` detector in `src/harness/runtime.py` for repeated identical tool errors and edit-without-verify loops.
- [ ] Add transcript repair on session resume for dangling `tool_calls` without `tool_result`.
