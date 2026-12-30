# Context Management — Master Guide, Interview Bank & 10-Day Content Factory

> Single source of truth for **Context Management & Compaction** in `building-agent-harness`. Combines engineering foundations, real codebase status, **$100k–$200k remote engineering interview questions + model answers**, and a **10-day content strategy** (one concept per day).

---

## Quick Status Overview

| Day | Concept | Codebase Status |
| :-- | :--- | :--- |
| 1 | Authoritative Transcript vs. Working Context (and Occupancy vs. Billing) | Implemented |
| 2 | Dynamic Model Metadata, Two Distinct Budgets & 10-Min TTL Cache | Implemented |
| 3 | Hybrid Token Estimation, Anchoring & Fingerprint Invalidation | Implemented |
| 4 | Why Compact at 80% Instead of 100% (Thresholding & Spike Safety) | Implemented |
| 5 | Live Tool-Output Capping & Offloading (Head + Tail Preview) | Implemented |
| 6 | Stale Observation Masking (Pre-Compaction Pruning Outside a Hot Tail) | Implemented |
| 7 | Mid-Turn Tool-Pair-Safe Compaction Boundaries (`tool_call_id`) | Implemented |
| 8 | Tail Preservation & Atomic Candidate Activation (Fail-Closed Safety) | Implemented |
| 9 | Chunked / Rolling Compaction & Stale File-Read Deduplication | Pending |
| 10 | Compaction Quality Evals (Retention, Grounding & Repeated Drift) | Pending |

---

## Day 1 — Authoritative Transcript vs. Working Context (and Occupancy vs. Billing)

**Status:** Implemented (`src/harness/session_events/`, `src/harness/memory/context_manager.py`, `src/harness/runtime.py`)

**Core Mental Model:**
A production harness separates **two different data structures** and **two different token numbers**:
1. **Authoritative Transcript (Append-only, on disk):** Every user, assistant, and tool message recorded outside the repo. Never deleted or overwritten by compaction; used for UI history, audit, recovery, and re-compaction.
2. **Working Context (Bounded, ephemeral per call):** `system_prompt` + `tool_definitions` + `skills` + `active_compaction_summary` + `recent_raw_messages`.
3. **Context Occupancy vs. Cumulative Usage:**
   - *Cumulative usage* = sum of tokens across all calls (billing telemetry; repeated history is counted every turn).
   - *Context occupancy* = rendered tokens in the **next single request** (decides whether compaction runs).

**Interview Question:**
> *"Why shouldn't compaction just overwrite `session.messages` with the summary? And why can't you use cumulative session tokens to decide when to compact?"*

**Strong Answer ($100k–$200k Bar):**
- **Never mutate the transcript:** A summary is *fallible derived state*. If the model hallucinates or drops an exact error line, overwriting `session.messages` permanently destroys evidence needed for debugging, UI replay, or future re-compaction with a better prompt/model.
- **Keep transcripts outside the repo:** Storing transcripts in app-data prevents accidental git commits and keeps repository search tools from reading raw session logs.
- **Occupancy ≠ cumulative billing:** A 10-turn session with 10k tokens per turn has 100k cumulative tokens billed, yet its *next-request occupancy* might only be 12k tokens. Compaction is triggered by next-request occupancy, never lifetime spend.

**Content Hook:** *"Stop overwriting chat history: the two data structures and two token numbers every agent harness must separate."*

---

## Day 2 — Dynamic Model Metadata, Two Distinct Budgets & 10-Min TTL Cache

**Status:** Implemented (`src/harness/providers/model_metadata.py`, `src/harness/settings/session.py`, `src/harness/api/routes/sessions.py`, `src/harness/api/runtime_factory.py`)

**Core Mental Model:**
Hardcoding context windows causes drift and surprise `context_length_exceeded` crashes. We resolve limits dynamically (with a 10-min in-memory TTL cache via `CATALOG_TTL_SECONDS = 600.0` and `time.monotonic()`) and track **two separate budgets**:

1. **Agent Turn Input Budget:**
   $$\text{Input Budget} = \text{Context Window} - \text{Max Output Tokens}$$
2. **Compaction Call Input Budget:**
   $$\text{Compaction Input Budget} = \text{Context Window} - \text{Max Output Tokens} - \text{Compaction Prompt}$$

Limit precedence: per-model override (`HARNESS_MODEL_LIMITS`) → global env override → discovered catalog (cached) → known defaults → fallback (`32,768 / 4,096`, clearly marked as an assumption).

**Interview Question:**
> *"Why can't your compaction call reuse the same token budget as a normal agent turn—and why shouldn't the runtime hit the provider's model catalog API on every turn?"*

**Strong Answer ($100k–$200k Bar):**
- **Separate budgets:** The compaction call adds its own system prompt overhead, disables tools (`tools=False`), and may even run on a *different* model/tokenizer with a smaller context window or output reserve. Using the main turn's budget can overflow the summarizer right when you need it most.
- **TTL cache + session persistence:** Fetching catalog metadata on every inference turn adds latency, rate-limit risk, and flakiness. Fetch on model selection/discovery, cache with a monotonic TTL (10 min), and persist resolved limits into `SessionSettings`.
- **Honest fallbacks:** Unknown models use explicit conservative defaults (`32,768 / 4,096`) labeled with `source="fallback"` so you never silently pretend a guess is verified capacity.

**Content Hook:** *"Two budgets, not one: why hardcoded context windows break agents—and how a 10-minute TTL cache keeps token math accurate."*

---

## Day 3 — Hybrid Token Estimation, Anchoring & Fingerprint Invalidation

**Status:** Implemented (`src/harness/memory/context_manager.py`, `src/harness/memory/context_config.py`)

**Core Mental Model:**
Not every provider exposes an exact token-count API, and counting every character from scratch drifts over long sessions. `ContextManager` uses a **hybrid anchored estimate**:
- **Anchor:** Start from the provider's latest reported `input_tokens + output_tokens`.
- **Delta:** Add `ceil(serialized_chars / 3.5)` for newly appended messages since that anchor.
- **Fingerprint Invalidation:** Tie the anchor to a persisted fingerprint of history, provider/model, system instructions, selected skills, and tool schemas. Any change (compaction, model switch, skill change, restart with different config) invalidates the anchor and falls back to a full local estimate.
- **Optional exact counting:** Called only when advertised and inside the near-threshold band (`75%–85%`), saving extra API round-trips when the prompt is clearly small.

**Interview Question:**
> *"If you don't have an exact tokenizer for a provider, how do you estimate context occupancy cheaply without drifting wildly—and what invalidates your estimate?"*

**Strong Answer ($100k–$200k Bar):**
- **Anchor + delta beats pure `chars/4`:** Using the provider's last real usage absorbs chat-template overhead, tool schema encoding, and tokenizer quirks automatically; you only approximate the *small delta* added since the last call.
- **Use a fingerprint, not just message count:** Switching a model, editing a system prompt, adding a `$skill`, or toggling tools changes the rendered prefix even if `len(messages)` didn't change. A request fingerprint catches every silent drift source—including across process restarts.
- **Call exact counting lazily:** Even when a token-count API exists, only pay the latency when your estimate enters the **near-threshold band** (e.g., 75%–85%).

**Content Hook:** *"Stop using naive `len(text) / 4`: hybrid anchored token counting and why request fingerprints save you from silent drift."*

---

## Day 4 — Why Compact at 80% Instead of 100% (Thresholding & Spike Safety)

**Status:** Implemented (`src/harness/memory/context_config.py`, `src/harness/memory/context_manager.py`, `src/harness/settings/workspace.py`, `src/harness/settings/session.py`, `ui/src/components/WorkspaceSettingsPanel.tsx`)

**Core Mental Model:**
Trigger compaction when estimated next-turn input hits `input_budget * compaction_threshold_ratio` (default **`0.80`**, configurable per workspace/session with sliders in Settings UI).

**Interview Question:**
> *"Why compact at 80% occupancy instead of waiting until 98% or catching the provider's `context_length_exceeded` error?"*

**Strong Answer ($100k–$200k Bar):**
- **Tool-output spikes:** Coding agents don't grow 50 tokens at a time—a single `git_diff` or test log can inject 5,000–15,000 tokens mid-loop. Waiting until 98% guarantees frequent hard overflows.
- **Estimation margin:** Without exact provider token counts, your heuristic can undercount by 10–15% (especially on code, JSON, or non-English text).
- **Quality cliff ("lost in the middle"):** Reasoning accuracy degrades *before* hitting the hard limit. Compacting at ~80% keeps attention focused.
- **Safety net:** Keep *one* reactive catch-and-retry on a recognized `context_length_exceeded` error per run as a fallback—never as the primary trigger.

**Content Hook:** *"Why waiting until 100% breaks coding agents: the real math behind the 80% compaction threshold."*

---

## Day 5 — Live Tool-Output Capping & Offloading (Head + Tail Preview)

**Status:** Implemented (`src/harness/memory/context_config.py`, `src/harness/memory/context_manager.py`, `src/harness/runtime.py`, `src/harness/settings/workspace.py`, `src/harness/settings/session.py`, `ui/src/components/WorkspaceSettingsPanel.tsx`)

**Core Mental Model:**
Before compaction can even run, a single giant tool output (e.g., 100k chars from `run_command`) can blow up the very next model call.
- Cap live tool outputs at **`MAX_TOOL_OUTPUT_CHARS = 12_000`** (configurable `>= 256` per workspace/session).
- **Offload** the full raw output to `<session_dir>/tool_outputs/<safe_tool_call_id>.txt` (outside the repo).
- Keep the **head + tail preview** (`6,000 + 6,000` chars) inline, plus a placeholder showing omitted char count, total line count, and the offloaded file path.
- Shared helper `cap_tool_output(...)` protects **both** live turns and compaction prompts.

**Interview Question:**
> *"Why keep head + tail instead of just truncating the end of a large tool output? And why offload the full text to disk instead of dropping it?"*

**Strong Answer ($100k–$200k Bar):**
- **Why head + tail:** Logs and test outputs put **context/command/headers at the top** and the **actual stack trace, summary, or error code at the bottom**. Truncating only the tail throws away the exact line the agent needs to fix the bug.
- **Why offload to disk (zero data loss):** If the real clue happened to sit in the omitted middle, the agent can inspect the saved path deliberately with targeted reads instead of permanently losing evidence or overflowing every subsequent turn.
- **Store outside the repo:** Keeps large transient outputs out of `git status` and prevents unrelated searches from scanning old logs.

**Content Hook:** *"One 100k-char test log shouldn't crash your agent: head+tail capping with lossless disk offloading."*

---

## Day 6 — Stale Observation Masking (Pre-Compaction Pruning Outside a Hot Tail)

**Status:** Implemented (`src/harness/memory/context_config.py`, `src/harness/memory/context_manager.py`, `src/harness/runtime.py`, `src/harness/settings/workspace.py`, `src/harness/settings/session.py`)

**Core Mental Model:**
Even after capping every tool output at 12,000 chars, accumulated old tool outputs still dominate prompt tokens and trigger expensive LLM compaction calls way too early.
`mask_stale_tool_outputs(...)` runs **non-destructively** when assembling the model-facing prompt:
- Leaves `session.messages` on disk and compaction's raw input untouched.
- Masks only `RoleEnum.TOOL` messages that are:
  1. **Outside the moving hot tail** (`i < len(messages) - hot_tail_messages`, default `8`, configurable `>= 0`),
  2. **Already consumed by an assistant message** (`i < last_assistant_idx`), and
  3. **Worth masking** (`len(content) >= 200` chars).
- Replaces them with a compact one-line placeholder: `[Stale tool output omitted: <tool> (<lines> lines, <chars> chars)]` — **preserving any `full output saved to: <path>` reference**.

**Interview Question:**
> *"What is the difference between observation masking and LLM compaction—and why run masking before compaction?"*

**Strong Answer ($100k–$200k Bar):**
- **Cost & latency:** Masking is **O(n), deterministic, zero-token, and lossless on disk**. Compaction is a slow, expensive, lossy LLM call that can introduce summarization hallucinations.
- **Use the hierarchy of cheap → expensive:**
  1. **Offload** giant outputs at execution time (Day 5),
  2. **Mask** old consumed tool outputs outside a hot tail at prompt-build time (Day 6),
  3. **Compact** with an LLM only as a last resort when even lean history hits 80% (Days 7–8).
- **Never mask unconsumed results:** If the assistant hasn't seen a tool result yet (`i >= last_assistant_idx`), masking it blinds the model to the exact output it just requested!

**Content Hook:** *"Stop calling an LLM to compress your agent's context: how stale observation masking delays compaction for free."*

---

## Day 7 — Mid-Turn Tool-Pair-Safe Compaction Boundaries (`tool_call_id`)

**Status:** Implemented (`src/harness/types/message.py`, `src/harness/memory/context_manager.py`, `src/harness/runtime.py`)

**Core Mental Model:**
Two classic compaction bugs break coding agents:
1. **Orphaned tool messages:** Cutting between `assistant(tool_calls)` and its matching `tool_result` violates provider API contracts (hard 400 error) and breaks reasoning.
2. **"Split only before `user` messages" fails mid-turn:** A coding agent often executes 20–30 tool calls after a single user message—leaving zero valid breakpoints until the turn finishes!

Our solution in `ContextManager.select_prefix`:
- Maintain `pending_tools` keyed by **`tool_call_id`** (falling back to tool `name`).
- Add IDs when seeing `assistant.tool_calls`; remove matching IDs on `tool` results.
- Every index where `pending_tools` becomes empty is a **safe compaction boundary**—even right in the middle of an agentic loop.

**Interview Question:**
> *"Why does 'only compact between user turns' fail for coding agents? And how do you find safe mid-turn boundaries when the model emits parallel tool calls?"*

**Strong Answer ($100k–$200k Bar):**
- **Why user-turn splitting fails:** Long autonomous debugging loops make dozens of tool calls on one user prompt. Waiting for the next user message means overflowing mid-run.
- **Why `tool_call_id` tracking works:** Parallel tool calls can return out of order or share the same tool name (e.g., two concurrent `read_file` calls). Tracking `pending_tools` by unique `tool_call_id` guarantees you only record a boundary when *every* requested result in a group has arrived.
- **Never split a protocol pair:** If the current exchange is still open and no earlier safe boundary exists, fail closed / pause rather than sending an invalid sequence.

**Content Hook:** *"Why 'split before user messages' breaks coding agents—and how `tool_call_id` tracking unlocks safe mid-turn compaction."*

---

## Day 8 — Tail Preservation & Atomic Candidate Activation (Fail-Closed Safety)

**Status:** Implemented (`src/harness/memory/context_config.py`, `src/harness/memory/context_manager.py`, `src/harness/api/runtime_factory.py`)

**Core Mental Model:**
- **Tail Preservation (`TAIL_PRESERVATION_RATIO`, default `0.20`):** Walk backward through safe breakpoints until the preserved raw tail `[cut..end]` reaches `>= tail_budget` tokens (falling back to the latest single safe breakpoint if only one exists).
- **Atomic / Fail-Closed Activation:**
  1. Generate candidate summary (`tools=False`).
  2. Reject empty, truncated, or tool-call responses.
  3. Rebuild the full candidate working context (system + summary + raw tail).
  4. **Recount** and activate the new summary *only* if the rebuilt request fits the budget and persists cleanly.
  5. Otherwise keep the previous active summary and pause safely.

**Interview Question:**
> *"Why preserve a raw token-based tail (instead of the last N messages) during compaction—and what should happen if the summarizer returns a bad or oversized summary?"*

**Strong Answer ($100k–$200k Bar):**
- **Token-based tail, not message count:** Five `"ok"` messages are 10 tokens; five `read_file` outputs are 30,000 tokens. A percentage of the input budget (e.g., 20%) keeps immediate working context predictable—preserving exact variable names, file paths, and error lines so the agent doesn't suffer post-compaction amnesia.
- **Fail closed, never lose state:** Treat the summary as a *candidate transaction*. Validate shape (non-empty, not truncated, no tool calls), re-check the full rebuilt request fits, and persist summary + coverage boundary together before swapping. If anything fails, keep the previous active summary and transcript intact and pause with an actionable error.
- **Summary is data, not policy:** Never inject the compacted summary as a system/developer instruction that could override permissions or safety rules.

**Content Hook:** *"Summary for continuity, raw tail for precision: why keeping 20% raw and activating summaries atomically prevents agent amnesia."*

---

## Day 9 — Chunked / Rolling Compaction & Stale File-Read Deduplication

**Status:** Pending (Roadmap Priorities 1 & 2)

**Core Mental Model:**
Two scaling gaps still exist when sessions grow truly huge:
1. **Oversized single prefix:** If only 1 safe breakpoint exists after a massive tool chain and `[0..cut]` exceeds `compaction_input_budget`, a single compaction call fails. Solution: split at complete group boundaries into budget-fitting chunks and fold summaries sequentially (**rolling summarization**).
2. **Stale file-read deduplication:** Agents often call `read_file` on the same file/range repeatedly. If a later read supersedes an earlier unchanged read, collapse/mask the older read in working context automatically.

**Interview Question:**
> *"What happens if the transcript prefix you want to summarize is itself larger than the summarizer's context window—and what other low-cost deduplication wins exist before running compaction?"*

**Strong Answer ($100k–$200k Bar):**
- **Chunked / rolling compaction:** Slice the uncovered prefix strictly at safe `tool_call_id` group boundaries so each chunk fits `compaction_input_budget`. Update a running summary sequentially (`summary_i = summarize(summary_{i-1} + chunk_i)`), preserving source references and capping total summary size and max chunk count so work stays bounded.
- **Stale file-read deduplication:** Track `(path, line_range)` (or content hash) across tool results. When a newer read covers the same range—or a write invalidates an earlier read—replace the older read with a tiny pointer (`[Superseded by later read of foo.py#L1-L80]`).
- **Compaction summary must not grow forever:** Enforce a size cap on the final summary; otherwise repeated rolling compactions drift into bloated prose.

**Content Hook:** *"When even your summarizer runs out of context: rolling chunked compaction and stale file-read deduplication."*

---

## Day 10 — Compaction Quality Evals (Retention, Grounding & Repeated Drift)

**Status:** Pending (Roadmap Priority 3)

**Core Mental Model:**
Token reduction alone is **not** success. A summary that shrinks 40k tokens to 500 tokens is worthless if it drops a constraint, hallucinates a decision, or forgets what file broke.

**Interview Question:**
> *"Your compaction unit tests all pass and you cut prompt size by 75%. How do you prove compaction didn't quietly lobotomize your agent—especially after 3 or 4 repeated compactions?"*

**Strong Answer ($100k–$200k Bar):**
- **Build retained-fact evals from real transcripts:** Define must-survive facts *before* compaction and grade after:
  - **Retention:** active objective, constraints, settled decisions, unresolved questions, pending actions, exact file/symbol pointers.
  - **Grounding:** no invented facts; inferred statements explicitly labeled (`Inferred:`); citations (`[messages 3, 8]`) point to real messages.
  - **Boundary & recovery integrity:** zero dropped/duplicated messages, zero split tool pairs, identical state after restart replay.
  - **Repeated compaction drift:** Run 3–5 chained compactions on long adversarial sessions (contradictory later updates, user corrections, long logs, empty categories) and check both **fact survival** and **summary size stability**.
- **Prompt before fine-tuning:** Only consider fine-tuning a small local summarizer once evals reveal *repeated, measurable failure patterns* that prompt fixes and validation can't solve.

**Content Hook:** *"Cutting 75% of tokens isn't success: how to actually evaluate agent context compaction (retention, grounding, and drift)."*

---

## How to Use This File as a 10-Day Content Factory

- **Format per day:** Pick one day's **Content Hook** → explain the **Core Mental Model** with a concrete example from `building-agent-harness` → share the **Interview Question** and 1–2 non-obvious tradeoffs from the Strong Answer → close with the codebase status ("Built / Next up").
- **Study loop:** Hide the *Strong Answer*, answer the *Interview Question* out loud in 90 seconds, then compare what you missed.
- **Next build candidates:** Day 9 (chunked/rolling compaction + stale file-read deduplication) and Day 10 (compaction retention/drift eval suite).
