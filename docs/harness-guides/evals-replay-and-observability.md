# Evals, Replay & Observability — Master Guide

> Single source of truth for **Golden Task Evals, Deterministic Replay, Harness A/B Experiments & Cost/Latency Observability** in `building-agent-harness`.

---

## Quick Status Overview

| Capability | Codebase Status | Primary Files |
| :--- | :--- | :--- |
| Unit & Contract Tests (HTTP Fixtures) | Implemented | `tests/`, `fixtures/` |
| Append-Only Transcript & Replay Primitives | Implemented | `src/harness/session_events/transcript.py`, `src/harness/session_events/replay.py` |
| End-to-End Task Benchmark Harness (SWE-style) | Pending | — |
| Skill Trigger Recall & Compaction Quality Evals | Pending | — |
| Per-Run Cost, Cache-Hit & Tool-Error Telemetry | Pending | — |

---

## 1. Core Mental Model

One of `building-agent-harness`'s core goals in `README.md` is:
> *"Hold the model constant while improving task completion, reliability, and efficiency through harness design."*

Without an eval harness, you are guessing. Unit tests prove the harness doesn't crash; **evals** prove whether a new compaction strategy, tool description, or skill actually improves pass rate, token spend, and step count.

---

## 2. What Is Implemented Today

- **Isolated Provider Fixtures (`fixtures/`, `tests/`):** Deterministic testing of provider adapters, tool validation, skill discovery, and context compaction.
- **Session Transcripts (`src/harness/session_events/`):** Full append-only event logs that can reconstruct session state.

---

## 3. What Is Missing vs. Codex & Claude Code

1. **Task-Level Benchmark Runner:**
   - Running a suite of real repo tasks (bug fix, feature add, refactor) in isolated git checkouts/containers and grading with deterministic test assertions.
2. **Subsystem Evals:**
   - **Skill Trigger Eval (Day 10):** Recall/precision of `load_skill` on golden prompts.
   - **Compaction Quality Eval (Day 10):** Does the agent retain exact file paths, error lines, and constraints after compaction?
3. **Trace Inspection & Cost/Latency Telemetry:**
   - Per-turn breakdown of TTFT, total latency, uncached vs. cached input tokens, tool-call failure rates, and step count distributions.

---

## 4. Key Interview Questions

1. *"How do you prove that a harness change (like observation masking or a new `apply_patch` schema) actually helped, rather than just getting lucky on two prompts?"*
2. *"Why are deterministic unit tests necessary but insufficient for evaluating `SKILL.md` descriptions and compaction prompts?"*

---

## 5. Next Implementation Milestones

- [ ] Build a lightweight eval runner in `scripts/` that runs golden repo tasks against isolated git checkouts and outputs pass rate, steps, and token cost.
- [ ] Add skill-trigger recall/precision evals and compaction retention evals.
- [ ] Aggregate per-session `cached_tokens`, `tool_error` rates, and latency metrics in session metadata.
