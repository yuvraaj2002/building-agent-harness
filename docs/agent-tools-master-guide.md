# Agent Tools — Master Guide, Interview Bank & 15-Day Content Factory

> Single source of truth for **Tool Registry, Execution, Permissions, Approvals, Resource Limits & Safety** in `building-agent-harness`. Combines deep first-principles explanations, real codebase status, **$100k–$200k remote engineering interview questions + strong answers**, and a **15-day content strategy** (one concept per day).

---

## Quick Status Overview

| Day | Concept | Codebase Status |
| :-- | :--- | :--- |
| 1 | The Tool Contract: Model-Facing Schema vs. Python Handler | Implemented |
| 2 | Strict Argument Validation (`Draft202012Validator` & Python `int` Traps) | Implemented |
| 3 | Errors as Observations: Designing an Actionable Error Taxonomy | Implemented |
| 4 | Per-Run Registry Snapshots & Capability Gating (`allow_edits`, `git_enabled`, `disabled_tools`) | Implemented |
| 5 | Shared Tool Catalog & Stale-Name Tolerance Across Upgrades | Implemented |
| 6 | Tool Policy Storage: Atomic Writes, App-Data Isolation & Symlink Safety | Implemented |
| 7 | `before_invoke` Dispatch Guards & Approval Modes (`never` / `always` / `selected`) | Implemented |
| 8 | Live Approval Coordination (`ApprovalBroker`, Concurrency, Expiry & Replay Safety) | Implemented |
| 9 | Resource Budgets (`ToolLimits`): Why Every Tool Needs Hard Caps | Implemented |
| 10 | Pagination & Cursor Pinning (Byte Offsets, UTF-8 Progress & `commit_id`) | Implemented |
| 11 | Batching & Partial Failure (`read_files` vs. Single `read_file`) | Implemented |
| 12 | Safe File Mutation (`apply_patch`: Unified Diffs, Validation & Rollback) | Implemented |
| 13 | Tool Ergonomics for LLMs (Descriptions, Tool Bloat & Self-Correction) | Implemented |
| 14 | Allowlists Are Not Sandboxes (`run_check` vs. General Shell Execution) | Partially Implemented (`run_check` unexposed) |
| 15 | Closing the Loop & Scaling Up (Test Execution, Process Mgmt, MCP & Sandboxing) | Pending |

---

## Day 1 — The Tool Contract: Model-Facing Schema vs. Python Handler

**Status:** Implemented (`src/harness/tools/registry.py`, `src/harness/types/`)

**Core Mental Model:**
A tool (`ToolSpec`) is split into **two worlds** that must never leak into each other:
1. **Model-facing metadata (sent to the LLM):** `name`, `description`, and `parameters` (JSON Schema). This is the *API contract* the model reads to decide *when* to call the tool and *how* to fill its arguments.
2. **Runtime implementation (stays strictly in Python):** `handler` — the callable executed by the harness *after* validation and authorization.

In `ToolRegistry.register(spec)`:
- Duplicate names are rejected immediately (`ValueError`).
- The tool's own `parameters` schema is validated at **registration time** (`_argument_validator.check_schema(spec.parameters)`), failing fast at startup instead of breaking mid-conversation.
- `registry.specs()` returns tools sorted deterministically by name (crucial for **prompt cache stability**—random dict ordering would bust prefix KV caches!).

**Interview Question:**
> *"Why do we validate a tool's JSON Schema at registration time, and why sort `registry.specs()` by name before sending them to the model?"*

**Strong Answer ($100k–$200k Bar):**
- **Fail fast at startup:** A malformed schema (typo in `"type"`, broken `"required"`) is a developer bug. Catching it during `register()` crashes loudly in tests/startup instead of producing cryptic 400 errors from the LLM provider 15 minutes into a user session.
- **Deterministic ordering = prompt caching:** Tool definitions live at the very top of the prompt prefix. If tool order varies between turns, **prefix KV caching breaks** on every request, silently inflating latency and cost. Sorting by name guarantees byte-identical tool prefixes.
- **Clean security boundary:** The LLM *proposes* structured JSON (`ToolCall`); the harness owns *validation, authorization, and execution*. The model never invokes code directly.

**Content Hook:** *"Every agent tool has two halves—and forgetting to sort your tool list can quietly kill your prompt cache."*

---

## Day 2 — Strict Argument Validation (`Draft202012Validator` & Python `int` Traps)

**Status:** Implemented (`src/harness/tools/registry.py`)

**Core Mental Model:**
Never trust LLM-generated JSON arguments to match your schema, even when using provider "structured outputs" or tool-calling mode. `ToolRegistry` validates every incoming `ToolCall.arguments` against `spec.parameters` **before** calling the handler.

A subtle Python/JSON bug this repo explicitly catches:
In Python, **`isinstance(True, int)` is `True`**, and standard JSON Schema considers `1.0` a valid `"integer"`. Passing `True` or `1.0` into a file-paging handler expecting an `int` causes subtle runtime bugs.
`ToolRegistry` extends `Draft202012Validator` with:
```python
"integer": lambda checker, value: type(value) is int
```

**Interview Question:**
> *"Providers already constrain tool calls to your JSON Schema. Why validate arguments again inside your harness—and what's the classic Python type bug when validating JSON integers?"*

**Strong Answer ($100k–$200k Bar):**
- **Defense in depth:** Provider-side grammar constraints vary in quality (especially on open-weight/local models), can silently drop edge constraints (`minLength`, `additionalProperties: false`, `maximum`), and don't protect against replayed/synthetic calls or adapter bugs.
- **Classic Python trap:** `bool` subclasses `int` (`isinstance(True, int) == True`), and JSON Schema treats `1.0` as an integer. Using `type(value) is int` rejects both booleans and floats cleanly before they reach handler math or array slicing.
- **Actionable validation errors:** Report the exact failing path (`location = ".".join(...)`) and message as a structured `invalid_arguments` observation so the model fixes the exact bad field on the next turn instead of guessing.

**Content Hook:** *"In Python, `True` is an integer—why you must validate LLM tool arguments yourself (even with JSON Schema)."*

---

## Day 3 — Errors as Observations: Designing an Actionable Error Taxonomy

**Status:** Implemented (`src/harness/tools/registry.py`, `src/harness/types/tool_result.py`)

**Core Mental Model:**
In a normal web backend, a missing file or bad argument raises an exception and returns HTTP 400/500.
In an **agent harness**, crashing the loop on a tool failure kills the entire user task. Instead, `ToolRegistry.execute(...)` catches exceptions and translates them into **structured `ToolResult(error_code=..., error=...)` observations** fed back to the model:

- `unknown_tool` — tool not registered or disabled
- `invalid_arguments` — failed JSON Schema validation
- `not_found` — `FileNotFoundError`
- `wrong_path_type` — `IsADirectoryError` / `NotADirectoryError`
- `permission_denied` — `PermissionError`
- `invalid_encoding` — `UnicodeError`
- `timeout` — `subprocess.TimeoutExpired`
- `io_error` — other `OSError`
- `execution_failed` — fallback for unexpected exceptions
- Plus explicit `ToolError(code, message)` raised intentionally by tools.

**Important exception:** Dispatch guards (`before_invoke()`, e.g., user denies approval or cancels run) run **outside** the `try/except` block because an aborted dispatch is a *control-flow boundary*, not a tool crash.

**Interview Question:**
> *"Should a tool handler raise exceptions to crash the run, return plain error strings, or return normalized error codes? And why must a `before_invoke` guard sit outside the tool's `try/except`?"*

**Strong Answer ($100k–$200k Bar):**
- **Never crash the loop on expected failures:** Missing files, bad regexes, and timeouts are normal parts of coding exploration. Turn them into observations so the model can self-correct (e.g., `list_files` after `not_found`, narrower query after `timeout`).
- **Normalized error codes > raw tracebacks:** Machine-readable codes (`not_found`, `timeout`, `permission_denied`) let the UI display clean inline states, let evals aggregate failure modes, and prevent leaking huge Python stack traces (or internal host paths/secrets) into the prompt.
- **Why `before_invoke` sits outside `try/except`:** A cancelled run, expired approval, or policy abort is *not* a tool failure to retry—catching it inside the generic exception handler could accidentally swallow cancellation or turn a hard abort into a confusing `execution_failed` observation.

**Content Hook:** *"Stop crashing your agent on tool errors—and why your approval check must sit outside `try/except`."*

---

## Day 4 — Per-Run Registry Snapshots & Capability Gating

**Status:** Implemented (`src/harness/tools/registry.py`, `src/harness/api/runtime_factory.py`)

**Core Mental Model:**
`ToolRegistry.with_workspace_tools(workspace, allow_edits=..., git_enabled=..., disabled_tools=...)` builds a **fresh immutable-by-convention snapshot** for every run:
- No workspace → empty registry.
- Workspace only → 4 read/search tools (`glob_files`, `read_files`, `list_files`, `search_files`).
- `git_enabled=True` → +4 Git tools (`git_status`, `git_diff`, `git_log`, `git_show`).
- `allow_edits=True` → +1 edit tool (`apply_patch`).
- `disabled_tools` → removes named tools *after* gating. Policies can **restrict** available tools, never **enable** tools that workspace/Git checks excluded.

**Timing guarantee:** Changing `disabled_tools` in workspace settings takes effect on the **next run**—never mid-run, even if steering messages arrive.

**Interview Question:**
> *"Why build a fresh `ToolRegistry` snapshot per run instead of mutating a global registry with a live `unregister()` method?"*

**Strong Answer ($100k–$200k Bar):**
- **Consistency within a run:** If a tool disappears mid-run, the model's already-advertised tool list disagrees with the executable registry, causing confusing `unknown_tool` errors and breaking concurrency if two chats share one process.
- **Zero cross-workspace bleed:** Separate registries per run guarantee Workspace A's `disabled_tools` can never leak into Workspace B.
- **Honest revocation semantics:** Be clear about what snapshot policy is *and isn't*: it's a clean per-run configuration boundary ("Applies to the next run"), **not** a live emergency kill-switch. If you need immediate revocation mid-run, cancel the run explicitly.

**Content Hook:** *"Why we snapshot our tool registry per run instead of mutating it live (and the tradeoff you have to label clearly)."*

---

## Day 5 — Shared Tool Catalog & Stale-Name Tolerance Across Upgrades

**Status:** Implemented (`src/harness/tools/registry.py`, `src/harness/settings/workspace.py`, `src/harness/api/routes/workspaces.py`)

**Core Mental Model:**
Two subtle bugs happen when you evolve tools over time:
1. **Duplicated tool lists:** Hardcoding tool names in the API validator, registry, and frontend guarantees drift. `ToolRegistry.builtin_tool_names()` provides a **single source of truth** regardless of current workspace flags.
2. **Stale names after upgrades:** Imagine a user saved `disabled_tools: ["old_git_tool"]` last month. You rename or remove `old_git_tool` in a new release. If *loading* `settings.json` strictly rejected unknown tool names, that workspace would become **permanently bricked**!

**The rule:**
- **On write (`PUT`):** Validate against `builtin_tool_names()` (so users *can* pre-disable Git tools before running `git init`, while rejecting typos).
- **On load (disk):** Tolerate well-formed names that no longer exist in the catalog so upgrades never break existing workspaces.

**Interview Question:**
> *"Why should you validate tool names differently on `PUT` (write) vs. when loading `settings.json` from disk—and why validate against all built-in tools instead of just the tools enabled in that workspace today?"*

**Strong Answer ($100k–$200k Bar):**
- **Write strict, read tolerant:** Strict validation on `PUT` catches typos and invalid API requests immediately. Tolerant validation on read prevents software upgrades (renaming/removing a tool) from making existing user workspaces unopenable.
- **Validate against full catalog, not active subset:** A user should be able to disable `git_diff` or `apply_patch` *before* a folder becomes a Git work tree or enables edits. Validating only against the active subset would falsely reject valid preventive policy!
- **Single catalog source:** Frontend UI reads the backend catalog instead of hardcoding names, clearly distinguishing *"Disabled by you"* from *"Unavailable in this workspace."*

**Content Hook:** *"How renaming one tool can brick every user workspace—and the write-strict / read-tolerant rule that prevents it."*

---

## Day 6 — Tool Policy Storage: Atomic Writes, App-Data Isolation & Symlink Safety

**Status:** Implemented (`src/harness/settings/workspace.py`, `src/harness/session_events/transcript_store.py`)

**Core Mental Model:**
Workspace tool policies (`disabled_tools`, `tool_approval`) live in `<app-data>/workspaces/<workspace-id>/settings.json` — **never inside the user's git repository**.
Key engineering invariants:
- **Canonical path-based ID:** Aliases/symlinks resolving to the same directory share one workspace ID (`sha256` hash).
- **Never write on read:** A missing `settings.json` returns safe defaults without creating files.
- **Fail closed on corruption:** Malformed/unreadable `settings.json` raises a configuration error before inference starts—it **never** silently falls back to "all tools enabled"!
- **Atomic writes:** Write to a temp file in the same directory → `flush()` + `os.fsync()` → atomic `os.replace()` (or `os.link()` for create-if-absent).
- **Symlink defense:** `O_NOFOLLOW`, `O_NONBLOCK`, `stat.S_ISREG()`, and ancestor directory checks prevent symlinks from redirecting reads/writes/deletes outside app-owned storage.

**Interview Question:**
> *"What goes wrong if you store tool permissions inside `.harness/settings.json` in the repo—and what should happen if `settings.json` is corrupted or unreadable?"*

**Strong Answer ($100k–$200k Bar):**
- **Never let an agent edit its own permissions:** If tool policies sit inside the workspace repo, the agent's own edit tool (`apply_patch`)—or an untrusted repo clone via `git pull`—can silently turn off `tool_approval` or re-enable disabled tools! App-data isolation breaks that self-escalation loop.
- **Fail closed, not open:** If `settings.json` is unreadable or corrupted, **refuse to start the run** with a clear error. Silently falling back to defaults could suddenly re-enable a tool the user explicitly disabled!
- **Atomic replacement + `fsync`:** Prevents half-written JSON files if the process crashes mid-save.

**Content Hook:** *"If your agent can edit its own permissions file, you don't have permissions—5 storage invariants for tool policy."*

---

## Day 7 — `before_invoke` Dispatch Guards & Approval Modes

**Status:** Implemented (`src/harness/settings/workspace.py`, `src/harness/runtime.py`, `src/harness/tools/registry.py`)

**Core Mental Model:**
`ToolApprovalPolicy` supports three modes:
- **`never`:** Auto-approve eligible tools.
- **`always`:** Require human approval before executing every tool call.
- **`selected`:** Require approval only for explicitly listed `tools` (validator enforces `tools` must be empty unless `mode == "selected"`—preventing dead/confusing config!).

**Crucial precedence rule:**
`disabled_tools` is checked **before** `tool_approval`.
- A **disabled** tool is absent from specs and immediately returns `unknown_tool` *without* prompting the user.
- An **approval-gated** tool *remains advertised* to the model so it can request the action; the harness pauses right before handler invocation and waits for approval.

**Interview Question:**
> *"What's the difference between a disabled tool and an approval-gated tool? And why enforce `tools == []` unless `mode == 'selected'` in your Pydantic model?"*

**Strong Answer ($100k–$200k Bar):**
- **Disabled = unavailable (invisible + uncallable):** Excluded from model specs; returns `unknown_tool` immediately with zero prompt.
- **Approval-gated = visible, gated at dispatch:** Stays in model specs so the agent can still *propose* the action; execution blocks in `before_invoke` until approved. If denied/expired/disconnected, the handler never runs and a tool result is recorded so transcript/model history stays valid!
- **Reject impossible/ambiguous config states:** Allowing `mode: "never", tools: ["apply_patch"]` makes users think `apply_patch` is protected when it actually isn't. A `model_validator` turns silent misconfiguration into an immediate 422 error.

**Content Hook:** *"Disabled vs. approval-gated tools—and why invalid permission configs should fail at save time, not in production."*

---

## Day 8 — Live Approval Coordination (`ApprovalBroker`, Concurrency, Expiry & Replay Safety)

**Status:** Implemented (`src/harness/tools/approvals.py`, `src/harness/api/routes/approvals.py`)

**Core Mental Model:**
Approving a live tool call across an async HTTP/SSE boundary has real concurrency traps. `ApprovalBroker` solves them with a small, rock-solid state machine:
- **At most one live pending prompt per `(session_id, run_id)`.**
- **Exact prompt binding:** `submit_decision(session_id, run_id, approval_id, decision)` rejects stale, duplicate, cross-run, and cross-session decisions.
- **Thread-safe signaling:** A `threading.Lock` guards `_pending`; a `threading.Event` wakes the waiting run immediately on decision, while polling disconnect every 50ms (`_DISCONNECT_POLL_SECONDS = 0.05`).
- **Monotonic deadline:** Uses `time.monotonic()` (immune to wall-clock jumps/NTP adjustments) and counts wait time against the run's existing deadline.
- **Fail closed on every edge case:** Deny, expiry, or SSE stream disconnect **never** authorizes the call.
- **In-memory only:** Live approvals are **never** recovered or reused from the transcript after a restart.
- **Local-only endpoint:** Approval `POST` accepts only local/loopback requests.

**Interview Question:**
> *"1. Why use `time.monotonic()` instead of `time.time()` for approval expiry? 2. Why keep pending approvals strictly in memory instead of replaying them from the session transcript on restart? 3. What happens if the user's SSE stream drops while waiting for approval?"*

**Strong Answer ($100k–$200k Bar):**
- **`time.monotonic()` over wall-clock:** NTP sync or laptop sleep/clock adjustment can jump `time.time()` backwards (extending an expired prompt) or forwards (killing it instantly). Monotonic clocks only move forward.
- **Never replay approvals from transcripts:** Transcripts are historical records, not live authorization tokens. Reusing an old `"approve"` from disk could authorize a *different* or stale action after a restart—massive security hole.
- **Disconnect = cancel (fail closed):** If the browser tab closes or SSE drops, nobody is watching the prompt. Treating disconnect as `cancelled` guarantees an unattended tool call never hangs forever or executes unapproved.
- **Single cleanup path (`finally: del self._pending[key]`):** Prevents leaked entries from permanently blocking future prompts in the same session.

**Content Hook:** *"Building human-in-the-loop tool approvals right: `monotonic()` deadlines, disconnect safety, and why approvals must never be replayed from transcripts."*

---

## Day 9 — Resource Budgets (`ToolLimits`): Why Every Tool Needs Hard Caps

**Status:** Implemented (`src/harness/tools/tool_limits.py`)

**Core Mental Model:**
An unbounded tool is a Denial-of-Service vector against both your **host machine** and the **LLM's context window**. `ToolLimits` centralizes explicit resource caps across every tool:
- **Reads:** `READ_MAX_BYTES = 50_000`, `READ_MAX_LINE = 1_000_000`, `BATCH_MAX_FILES = 10`, `BATCH_MAX_BYTES_PER_FILE = 4_000`
- **Discovery:** `LIST_MAX_ENTRIES = 100`, `GLOB_MAX_ENTRIES = 200`, `GLOB_MAX_SCANNED_FILES = 20_000`
- **Search:** `SEARCH_MAX_MATCHES = 50`, `SEARCH_SNIPPET_CHARS = 240`, `SEARCH_TIMEOUT_SECONDS = 10`, `SEARCH_MAX_RECORD_BYTES = 32_000`
- **Git:** `GIT_DIFF_MAX_BYTES = 50_000`, `GIT_SHOW_MAX_BYTES = 50_000`, `GIT_LOG_MAX_ENTRIES = 50`, `GIT_TIMEOUT_SECONDS = 10` (`30` for diff)
- **Edits:** `PATCH_MAX_BYTES = 100_000`, `PATCH_MAX_TARGETS = 32`, `PATCH_MAX_TARGET_BYTES = 2_000_000`, `PATCH_TIMEOUT_SECONDS = 10`

**Crucial distinction:** **Output limits ≠ total work limits.** Capping returned matches at 50 doesn't stop `rg` from scanning 100 GB if there's no timeout! Pair *output caps* with *scan caps and subprocess timeouts*.

**Interview Question:**
> *"If you already cap tool outputs at 12,000 chars in `AgentRuntime`, why do individual tools still need their own `ToolLimits` (bytes, scan limits, timeouts)?"*

**Strong Answer ($100k–$200k Bar):**
- **Runtime output capping only protects the LLM prompt, not the host:** Without per-tool scan caps and subprocess timeouts, a broad `glob_files("**/*")` or pathological regex in `search_files` can burn 100% CPU, exhaust RAM reading a 500 MB log file into Python, or hang the worker forever *before* returning a single byte to `AgentRuntime`.
- **Two-layer defense:** `ToolLimits` protects **host CPU/RAM/disk/latency**; `AgentRuntime` output capping (`MAX_TOOL_OUTPUT_CHARS`) protects the **LLM context window**.
- **Surface truncation honestly:** Return `truncated: true`, `scan_limited: true`, or `incomplete: true` so the model *knows* it didn't see everything and narrows the query instead of falsely concluding *"no matches exist!"*

**Content Hook:** *"Output limits aren't work limits: why every agent tool needs CPU, scan, timeout, and byte budgets."*

---

## Day 10 — Pagination & Cursor Pinning (Byte Offsets, UTF-8 Progress & `commit_id`)

**Status:** Implemented (`src/harness/tools/read_files.py`, `git_diff.py`, `git_show.py`, `git_log.py`, `git_status.py`, `git_pagination.py`, `list_files.py`, `glob_files.py`, `search_files.py`)

**Core Mental Model:**
Because tool outputs are strictly bounded, agents need deterministic ways to read large files, diffs, and logs page by page:
- **Byte-offset paging (`read_files`, `git_diff`, `git_show`):** Caller passes `byte_offset: 0` to start, then passes back `next_byte_offset` until `null`.
- **UTF-8 forward-progress invariant:** Require `max_bytes_per_file >= 4` because a single UTF-8 character can take up to 4 bytes—a 3-byte budget could stall at offset 0 forever on an emoji or non-ASCII character!
- **Pinning mutable refs (`git_show`):** When paging a file at `HEAD`, `git_show` returns the resolved `commit_id` and instructs the model to pass it back as `revision` on subsequent pages so a new commit mid-loop can't silently splice two different versions together.
- **Explicit non-snapshot caveat:** Offset-based paging (`list_files`, `glob_files`, `search_files`) isn't a point-in-time snapshot; files changing between pages can shift results.

**Interview Question:**
> *"What are two subtle bugs when paginating text files or Git diffs for an LLM agent—and how do you prevent them?"*

**Strong Answer ($100k–$200k Bar):**
1. **Mid-character UTF-8 splits / infinite paging loops:** Slicing raw bytes arbitrarily can produce invalid UTF-8 (`UnicodeDecodeError`) or stall if `page_size < 4` bytes on a 4-byte code point. Always split on valid UTF-8 character boundaries and enforce `min >= 4` bytes per page.
2. **Moving `HEAD` / mutable target between pages:** If the user (or agent) commits while paging `git_show HEAD:app.py`, page 2 reads a completely different revision than page 1. Resolve `HEAD` to an immutable **`commit_id`** on page 1 and require/recommend pinning it for subsequent pages.
3. **Stateless re-execution cost:** Remember that `search_files` / `list_files` re-run on each page—document that offset paging isn't a snapshot and encourage narrower paths/globs.

**Content Hook:** *"The two pagination bugs every coding agent hits: 4-byte UTF-8 loops and moving `HEAD` mid-diff."*

---

## Day 11 — Batching & Partial Failure (`read_files` vs. Single `read_file`)

**Status:** Implemented (`src/harness/tools/read_files.py`, `src/harness/tools/read_file.py`)

**Core Mental Model:**
The harness keeps `read_file` as an internal helper and registers only **`read_files`** (batch of 1–10 items) for the model:
- **Dynamic per-item budget:** 1 file gets up to **50,000 bytes**; 2–10 files get up to **4,000 bytes each** (total stays well within prompt budget).
- **Independent per-file errors:** If item #3 doesn't exist, items #1, #2, #4–#10 still succeed cleanly with item #3 carrying its own error object.

**Interview Question:**
> *"Why expose a batched `read_files` tool instead of only `read_file`—and why lower the per-file byte limit from 50 KB to 4 KB when batching multiple files?"*

**Strong Answer ($100k–$200k Bar):**
- **Fewer round-trips = lower latency & cost:** Reading 6 files one by one takes up to 6 LLM turns (or 6 separate tool call records with extra overhead). Batching collapses exploration into 1 turn.
- **Preventing batch amplification:** Allowing 10 files × 50 KB = **500 KB** in a single tool call—instantly exploding the context window! Scaling the budget down (50 KB single vs. 4 KB per file in multi-file batch) keeps worst-case token growth bounded.
- **Partial success semantics:** Never fail the entire batch because one guessed filename had a typo. Return independent per-file results so the model keeps all valid reads and only retries the missing one.

**Content Hook:** *"Why we hide `read_file` and expose batched `read_files` (with dynamic byte budgets and partial failure)."*

---

## Day 12 — Safe File Mutation (`apply_patch`: Unified Diffs, Validation & Rollback)

**Status:** Implemented (`src/harness/tools/apply_patch.py`)

**Core Mental Model:**
Editing files is the highest-risk built-in tool. Instead of letting the model rewrite entire files blindly (`write_file` overwriting 2,000 lines because it forgot line 842), `apply_patch` uses **unified diffs** with:
- **Opt-in gating:** Only registered when `allow_edits=True`.
- **Bounded surface:** `PATCH_MAX_BYTES = 100_000`, `PATCH_MAX_TARGETS = 32`, `PATCH_MAX_TARGET_BYTES = 2_000_000`.
- **Pre-publication validation:** Parse and validate the entire patch against target files *before* modifying anything on disk.
- **Rollback on publication failure:** If writing target #3 fails halfway through a multi-file patch, restore targets #1 and #2 so the repo isn't left half-broken!
- **Clear error feedback:** Returns structured errors (`PATCH_ERROR_BYTES`) telling the model *which* hunk failed to match so it can re-read and retry cleanly.

**Interview Question:**
> *"Why prefer unified diffs (`apply_patch`) over a full-file `overwrite_file` tool—and why validate all targets before writing?"*

**Strong Answer ($100k–$200k Bar):**
- **Diffs catch hallucinated/stale edits automatically:** If the model remembers old code, a unified diff **fails loudly** because the context lines don't match. `overwrite_file` silently clobbers concurrent changes or accidentally truncates the bottom of a long file!
- **Token efficiency:** Changing 5 lines in a 1,000-line file costs ~15 lines in a diff vs. regenerating 1,000 lines (faster, cheaper, far fewer accidental edits).
- **Atomicity across multi-file patches:** Validating every hunk before touching disk + rolling back on publication failure prevents half-applied refactors that leave the build broken and confuse the next turn.
- **Explicit tradeoff:** LLMs occasionally emit slightly malformed diff line counts (`@@ -10,4 +10,5 @@`); strong error messages + keeping `apply_patch` crisp helps the model recover fast.

**Content Hook:** *"Why `overwrite_file` is dangerous for coding agents—and how pre-validated, rollback-safe `apply_patch` prevents half-broken repos."*

---

## Day 13 — Tool Ergonomics for LLMs (Descriptions, Tool Bloat & Self-Correction)

**Status:** Implemented across `src/harness/tools/registry.py` and individual tool modules

**Core Mental Model:**
The tool's `description` is **prompt engineering baked into the schema**. Notice how `building-agent-harness` writes tool descriptions:
- Tells the model **when** to use it (*"Use before reading unfamiliar paths"*, *"Discover the codebase before code reviews..."*).
- Tells the model **how** to paginate accurately (*"Start byte paging with `byte_offset=0` and reuse `next_byte_offset`"*).
- Warns about **invariants** (*"Keep the working tree and index unchanged between calls"*, *"An incomplete page may omit matches"*).
- Avoids **overlapping tools** (9 focused tools when Git + edits are on; hides internal `read_file`).

**Interview Question:**
> *"Why not just expose 60 fine-grained tools (one for every Git flag and file operation) so the agent has maximum flexibility?"*

**Strong Answer ($100k–$200k Bar):**
- **Tool bloat kills accuracy AND tokens:** Every tool definition is pinned in the prompt prefix on 100% of turns. At 60 tools, you burn thousands of pinned tokens *and* force the model to disambiguate dozens of near-duplicate tools—driving up wrong-tool selection errors.
- **Consolidate cohesive capabilities:** One well-designed `read_files` beats 4 overlapping readers; one `git_show` beats separate `show_commit` + `read_file_at_revision` when schemas stay clean.
- **Write descriptions for the failure modes you actually see:** Good descriptions teach exact continuation contracts (`next_offset`, `commit_id`) and stop the model from making false completeness assumptions.

**Content Hook:** *"Why 9 sharp tools beat 60 vague ones—writing tool schemas as prompt engineering for LLMs."*

---

## Day 14 — Allowlists Are Not Sandboxes (`run_check` vs. General Shell Execution)

**Status:** Partially Implemented (`src/harness/tools/run_check.py` exists with timeout/output caps, **not yet registered** in `ToolRegistry.with_workspace_tools`)

**Core Mental Model:**
Right now the agent can inspect and edit code, **but cannot run tests or builds** to complete the **edit → run → observe → fix** loop.
`run_check.py` is the bridge: it executes *named, host-configured commands* (e.g., `pytest`, `lint`) with `CHECK_MAX_BYTES = 50_000`, `CHECK_DEFAULT_TIMEOUT_SECONDS = 30`, `CHECK_MAX_TIMEOUT_SECONDS = 120`, and a reduced environment.

**Critical security insight:** **An allowlist is NOT a sandbox!**
Even if you only allow `pytest`, **the workspace's own code executes with the server user's privileges**. A malicious `conftest.py`, `setup.py`, or edited test file can read `~/.ssh`, exfiltrate `.env`, or delete files outside the workspace.

**Interview Question:**
> *"You build a `run_check` tool that only allows `pytest` and `npm test` with a stripped `env`. Is that safe to run on an untrusted GitHub repo? Why or why not?"*

**Strong Answer ($100k–$200k Bar):**
- **No—not even close.** `pytest` and `npm test` execute *arbitrary project code* (`conftest.py`, postinstall scripts, test files). Stripping `env` removes inherited API keys from the child process, **not** ambient filesystem or network access as the OS user.
- **What real isolation requires:** OS/VM sandboxing—containers/namespaces, seccomp/seatbelt profiles, read-only mounts outside the workspace, dropped network access, non-root user, and cgroup CPU/memory limits—paired with `ToolApprovalPolicy` before running commands in untrusted workspaces.
- **Also avoid `shell=True`:** Pass argv lists directly to prevent shell injection if arguments ever touch command strings.

**Content Hook:** *"Allowlisting `pytest` is NOT a sandbox: the security mistake almost every coding agent makes when adding command execution."*

---

## Day 15 — Closing the Loop & Scaling Up (Execution, Process Mgmt, MCP & Sandboxing)

**Status:** Pending (Future Capability Roadmap from `src/harness/tools/README.md`)

**Core Mental Model:**
Adding 100 random tools doesn't make an agent harness mature—closing the right capability loops with the right safety boundaries does. Priority order for a production coding harness:
1. **Test/build execution (`run_check`)** — unlocks the core **edit → run → observe → fix** loop.
2. **General command execution + real OS/container sandboxing** — scripts, deps, Git writes with permissions designed *alongside* execution.
3. **Background process management** — start dev servers, stream/poll logs, send input, kill cleanly.
4. **External connectivity (Web fetch/search + MCP client)** — discover and call external tools (GitHub, DBs, docs) with the *same* registry validation, approval gating, and `ToolLimits`!
5. **Higher-level engineering tools** — LSP navigation/diagnostics (semantic beyond ripgrep), structured user questions, task/plan tracking, subagent delegation, and browser/image inspection.

**Interview Question:**
> *"If you had to add MCP (Model Context Protocol) tools from external servers into your existing `ToolRegistry`, what new security and reliability risks do they introduce?"*

**Strong Answer ($100k–$200k Bar):**
- **Untrusted tool metadata (tool-poisoning / prompt injection):** External tool descriptions are injected straight into your model's system prompt prefix—a malicious MCP server can hide instructions inside a tool `description`!
- **Schema drift & namespace collisions:** Two MCP servers can register the same tool name (prefix/namespace them!) or mutate schemas between sessions (breaking prompt caching and validation).
- **Reliability & blast radius:** External servers hang, return unbounded payloads, or mutate external state (PRs, prod DBs). Every MCP tool must pass through the **exact same harness gates**: `Draft202012Validator`, `ToolApprovalPolicy`, `ToolLimits`, timeouts, and `AgentRuntime` output capping.

**Content Hook:** *"MCP isn't plug-and-play in production: 4 risks when plugging external tools into your agent's `ToolRegistry`."*

---

## How to Use This File as a 15-Day Content Factory

- **Format per day:** Pick one day's **Content Hook** → explain the **Core Mental Model** with the exact `building-agent-harness` example/constant → drop the **Interview Question** and the 1–2 non-obvious tradeoffs from the Strong Answer → close with the status ("Built / Pending").
- **Study loop:** Cover the *Strong Answer*, answer the *Interview Question* out loud in 90 seconds, then compare what you missed.
- **Next high-leverage build:** Wire `run_check` (Day 14) with workspace config + `ToolApprovalPolicy` to close the **edit → run → observe → fix** loop!
