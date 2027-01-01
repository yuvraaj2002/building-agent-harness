# Subagents & Multi-Agent Orchestration — Master Guide

> Single source of truth for **Subagent Spawning, Context Isolation, Parallel Workers & Delegation Contracts** in `building-agent-harness`.

---

## Quick Status Overview

| Capability | Codebase Status | Primary Files |
| :--- | :--- | :--- |
| Subagent Tool (`spawn_agent` / `delegate`) | Pending | — |
| Context & Transcript Isolation for Child Runs | Pending | — |
| Read-Only Research vs. Worktree Writer Modes | Pending | — |
| Budget, Depth & Cancellation Propagation | Pending | — |

---

## 1. Core Mental Model

Why do Codex and Claude Code spawn subagents instead of doing everything in one loop?
**Not just for parallelism—primarily for context isolation.**
Exploring 30 files to find a bug pollutes the main agent's context window with 40k tokens of dead-end reads. A subagent runs that noisy exploration in its own ephemeral context and returns only a **compact, structured finding** to the parent.

---

## 2. What Is Missing vs. Codex & Claude Code

1. **Typed Subagent Roles / Modes:**
   - **Researcher (read-only):** Inherits workspace read tools, no write/shell mutation, cheap/fast model optional.
   - **Worker (isolated writer):** Runs in its own Git worktree (`isolation: "worktree"`) when editing files in parallel with other workers.
2. **Parent–Child Contract:**
   - Explicit task brief + expected return format, child transcript stored separately in app-data, and only the final summary injected into the parent's tool result.
3. **Safety & Resource Controls:**
   - Max recursion depth (e.g., depth=1 by default so subagents don't spawn subagents uncontrollably), shared/split token & step budgets, and **cancellation propagation** (stopping the parent cancels all active children).
4. **Approval Propagation:**
   - How a background/child agent handles `ToolApprovalPolicy` (either bubbling approval requests to the parent UI or failing closed on unapproved actions).

---

## 3. Key Interview Questions

1. *"What is the #1 reason to use a subagent even for a strictly sequential task? (Hint: it's not speed.)"*
2. *"If two subagents edit files in parallel, what breaks if they share a working directory—and how do you coordinate them safely?"*
3. *"How should `ToolApprovalPolicy` and `ContextManager` budgets behave across parent and child agents?"*

---

## 4. Next Implementation Milestones

- [ ] Define `SubagentSpec` and child runtime launcher reusing `runtime_factory.py` with isolated session transcripts.
- [ ] Add `delegate_task` tool with `mode="readonly" | "worktree"`, `max_depth=1`, and cancellation propagation.
- [ ] Surface child-agent progress and collapsible transcripts in the UI SSE stream.
