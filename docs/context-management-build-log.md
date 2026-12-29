# Context Management: Build Log & Optimization Roadmap

> Living engineering & study notes for `building-agent-harness` — tracking what we designed from first principles, what is implemented in the codebase, and what remains to build a production-grade agent harness. Formatted so each section can also serve as source material for technical posts.

---

## Core Mental Model

Every LLM call only sees what fits inside its **context window**. Anything outside is forgotten; anything irrelevant or bloated wastes tokens and degrades reasoning quality.

We separate **two distinct budgets**:

1. **Agent Turn Input Budget**
   $$\text{Input Budget} = \text{Context Window} - \text{Max Output Tokens}$$
   Contains:
   - **Pinned:** `system_prompt` + `tool_definitions` + `skills` (if active)
   - **Dynamic:** `compaction_summary` + `recent_raw_messages`
2. **Compaction Call Input Budget**
   $$\text{Compaction Input Budget} = \text{Context Window} - \text{Max Output Tokens} - \text{Compaction Prompt}$$
   Runs as a separate `tools=False` call containing only the compaction prompt and the older transcript prefix `[0..cut]` to summarize.

---

## Implemented So Far

### 1. Dynamic Provider Model Metadata + 10-Min TTL Cache
- **Problem:** Hardcoded or stale per-model env overrides drift from reality and cause unexpected `context_length_exceeded` errors.
- **Solution:**
  - When selecting a model/provider (`PUT /sessions/{session_id}/settings`), fetch up-to-date `context_window` and `max_output_tokens` from the provider catalog.
  - Cache catalog results in memory with a **10-minute TTL** (`CATALOG_TTL_SECONDS = 600.0` via `time.monotonic()`) so switching between models doesn't hammer provider APIs.
  - Persist resolved limits into `SessionSettings` so `build_runtime_for_session` uses them immediately.
- **Code:** `src/harness/providers/model_metadata.py`, `src/harness/settings/session.py`, `src/harness/api/routes/sessions.py`, `src/harness/api/runtime_factory.py`
- **Post takeaway:** *Why you shouldn't hardcode context windows—and how a 10-minute TTL cache + session persistence keeps token math accurate without extra API latency.*

### 2. Token Budget & 80–85% Compaction Threshold
- **Problem:** Waiting until 100% occupancy fails because a single tool result can spike thousands of tokens mid-loop, and model reasoning quality degrades as the context nears capacity.
- **Solution:**
  - Trigger compaction when estimated next-turn input reaches `input_budget * compaction_threshold_ratio` (default `0.80`).
  - Hybrid token estimation: anchor to the latest provider-reported `input_tokens + output_tokens`, plus `ceil(chars / 3.5)` for newly added messages, invalidated by a request fingerprint.
- **Code:** `src/harness/memory/context_config.py`, `src/harness/memory/context_manager.py`
- **Post takeaway:** *Why production harnesses compact at 80% instead of 100%—cost, tool-output spikes, and the "lost in the middle" quality cliff.*

### 3. Mid-Turn Tool-Pair-Safe Compaction Boundaries
- **Problem:**
  - Cutting arbitrarily can orphan a `tool_result` without its `assistant(tool_calls)` parent (which provider APIs reject and models can't interpret).
  - Only splitting at `user` messages breaks **mid-turn compaction**: if an assistant makes 20–30 tool calls after a single user message, there would be zero valid breakpoints!
- **Solution:**
  - Track `pending_tools` by `tool_call_id` (falling back to tool `name`).
  - Add IDs from `assistant.tool_calls`; remove matching IDs on `tool` results.
  - Whenever `pending_tools` becomes empty, record a **safe compaction boundary**—even in the middle of an agentic turn.
- **Code:** `src/harness/types/message.py` (`Message.tool_call_id`), `src/harness/memory/context_manager.py` (`ContextManager.select_prefix`), `src/harness/runtime.py` (`AgentRuntime.compact_session`)
- **Post takeaway:** *Why "split before user messages" fails for coding agents—and how tracking `pending_tools` by `tool_call_id` unlocks safe mid-turn compaction.*

### 4. Tail Preservation (`TAIL_PRESERVATION_RATIO`)
- **Problem:** Summarizing *everything* up to the latest message wipes out immediate working context (exact file paths, recent errors, exact variable names) right when the agent needs it most.
- **Solution:**
  - Keep a raw tail of recent messages equal to `tail_preservation_ratio` (default `0.20` = 20% of the agent turn input budget).
  - Walk backward through safe breakpoints until the preserved tail `[cut..end]` reaches `>= tail_budget` tokens.
  - If only **one** safe breakpoint exists, fall back to that latest breakpoint.
- **Code:** `src/harness/memory/context_config.py`, `src/harness/memory/context_manager.py`, `src/harness/api/runtime_factory.py`
- **Post takeaway:** *Summary for long-term continuity, raw tail for immediate precision—why keeping the last 20% of tokens raw prevents "amnesia" after compaction.*

### 5. User-Configurable Compaction & Tail Ratios + Full-View Settings UI
- **Problem:** Hardcoded ratios don't fit every workflow (e.g., short-context local models vs. 200k+ frontier models).
- **Solution:**
  - Exposed `compaction_threshold_ratio` `(0, 1]` and `tail_preservation_ratio` `[0, 1)` in both `WorkspaceSettings` and `SessionSettings` (with session-level inheritance & override).
  - Redesigned the Settings UI with interactive sliders, a live visual budget bar, percentage pills, and a full-screen expand/restore mode.
- **Code:** `src/harness/settings/workspace.py`, `src/harness/settings/session.py`, `src/harness/api/routes/workspaces.py`, `src/harness/api/routes/sessions.py`, `ui/src/components/WorkspaceSettingsPanel.tsx`

### 6. Live Tool-Output Capping & Offloading
- **Problem:** A single giant tool output (e.g., 100k chars from `run_command` or `read_file`) used to enter `session.messages` raw, risking an immediate `context_length_exceeded` error on the very next model call before compaction could even run.
- **Solution:**
  - Shared `MAX_TOOL_OUTPUT_CHARS = 12_000` constant and `cap_tool_output(...)` helper used by both `AgentRuntime` (live execution) and `ContextManager` (compaction prompts).
  - In `AgentRuntime.advance()` -> `append_tool_result()`, if `len(content) > max_tool_output_chars`, the full raw output is offloaded to `<session_dir>/tool_outputs/<safe_tool_call_id>.txt` (outside the workspace repo) and the message stored in `session.messages` keeps the **head + tail** preview (`6,000 + 6,000` chars by default) with a placeholder showing omitted char count, total line count, and the offloaded file path.
  - Exposed `max_tool_output_chars` (`>= 256`, default `12_000`) in `WorkspaceSettings`, `SessionSettings` (with workspace inheritance & override), `GET`/`PUT` APIs, `build_runtime_for_session`, and the Settings UI (`WorkspaceSettingsPanel.tsx`).
- **Code:** `src/harness/memory/context_config.py`, `src/harness/memory/context_manager.py`, `src/harness/runtime.py`, `src/harness/settings/workspace.py`, `src/harness/settings/session.py`, `src/harness/api/runtime_factory.py`, `src/harness/api/services/session_execution.py`, `ui/src/components/WorkspaceSettingsPanel.tsx`
- **Post takeaway:** *Why capping tool outputs at execution time (head + tail inline, full log offloaded to disk) protects both live turns and compaction calls with zero data loss.*

### 7. Stale Observation Masking (Pre-Compaction Pruning)
- **Problem:** Even after capping individual tool outputs at `12,000` chars, accumulated tool results still dominate prompt tokens and trigger expensive LLM compaction calls earlier than necessary.
- **Solution:**
  - Added `HOT_TAIL_MESSAGES = 8` and `MIN_MASKABLE_TOOL_OUTPUT_CHARS = 200` in `context_config.py`.
  - Implemented non-destructive `mask_stale_tool_outputs(messages, hot_tail_messages=..., min_chars=...)` in `context_manager.py`:
    - Keeps `session.messages` on disk and compaction's `tail` untouched so UI transcripts and compaction summaries preserve full history.
    - Masks only `RoleEnum.TOOL` messages in the model-facing `history` when they fall **outside the moving hot tail** (`i < len(messages) - hot_tail_messages`), **have already been consumed by an assistant message** (`i < last_assistant_idx`), and meet `len(content) >= min_chars`.
    - Replaces them with a compact one-line placeholder (`[Stale tool output omitted: <tool> (<lines> lines, <chars> chars)]`) while preserving any `full output saved to: <path>` reference from offloaded outputs.
  - Wired `hot_tail_messages` into `AgentRuntime._model_input()` (applied before inserting `system_context`, so `_measure_context()` counts the lean masked prompt and delays compaction).
  - Exposed `hot_tail_messages` (`int >= 0`, default `8`) in `WorkspaceSettings`, `SessionSettings` (with workspace inheritance & override), `GET`/`PUT` APIs, `runtime_factory.py`, and the Settings UI (`WorkspaceSettingsPanel.tsx`).
- **Code:** `src/harness/memory/context_config.py`, `src/harness/memory/context_manager.py`, `src/harness/runtime.py`, `src/harness/settings/workspace.py`, `src/harness/settings/session.py`, `src/harness/api/runtime_factory.py`, `ui/src/api/types.ts`, `ui/src/components/WorkspaceSettingsPanel.tsx`
- **Post takeaway:** *Offload huge outputs at execution time, mask old consumed outputs outside a moving hot tail at prompt-build time, and keep the raw transcript immutable — compaction becomes the last resort instead of the first.*

---

## Yet To Implement (Roadmap)

### Priority 1 (Current Focus): Chunked / Rolling Compaction Fallback
- **Why:** If only 1 safe breakpoint exists after a long tool-call chain and the prefix `[0..cut]` still exceeds `context_window - max_output_tokens - compaction_prompt`, a single compaction call would fail.
- **Planned Design:** Split oversized prefixes into budget-fitting chunks and update the summary sequentially (rolling summarization).

### Priority 2: Stale File-Read Deduplication
- **Why:** Agents often `read_file` the same file multiple times across a session.
- **Planned Design:** If the same file/range is read again later without modification (or superseded by a newer read), mask/collapse the older read in working context.

### Priority 3: Structured Markdown Compaction Quality & Verification
- **Why:** Compaction summaries must reliably preserve active goals, modified files, key decisions, constraints, and exact errors without drifting.
- **Planned Design:** Audit and refine `src/harness/prompts/context_compaction_prompt.py` and add evaluation/verification tests for multi-compaction continuity.

---

### Other Deferred Project Items (Outside Context Management)
- **Terminal Persistence:** Keeping workspace terminal PTY sessions alive across UI reloads / reconnects.
