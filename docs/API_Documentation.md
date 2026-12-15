# Harness HTTP API

Contract for wiring the React `ui/` to the Python FastAPI bridge.  
Keep this file updated as endpoints land. Design context: [ui-sse-bridge-plan.md](./ui-sse-bridge-plan.md).

**Base URL (local):** `http://127.0.0.1:8000`  
**Start server:** `uv run harness` (or `uv run python -m harness.api` / `uv run uvicorn harness.api.app:app --host 127.0.0.1 --port 8000`)  
**UI proxy:** Vite rewrites `/api/*` → `http://127.0.0.1:8000/*`  
**Interactive docs:** Scalar at `http://127.0.0.1:8000/scalar` and Swagger UI at `http://127.0.0.1:8000/docs`. Both use `/openapi.json`. Scalar loads its JavaScript from a CDN.

**Session storage:** One `transcript.jsonl` per session under `HARNESS_DATA_DIR` or the OS application data directory.

---

## Status legend

| Status | Meaning |
|--------|---------|
| **Live** | Implemented and tested |
| **Planned** | Specified for UI integration; not implemented yet |

---

## Endpoint index

| Method | Path | Status |
|--------|------|--------|
| `GET` | `/health` | Live |
| `GET` | `/skills` | Live |
| `POST` | `/workspaces/inspect` | Live |
| `POST` | `/sessions` | Live |
| `GET` | `/sessions/{session_id}` | Live |
| `PATCH` | `/sessions/{session_id}/model` | Live |
| `POST` | `/sessions/{session_id}/clear` | Live |
| `GET` | `/sessions/{session_id}/context` | Live |
| `POST` | `/sessions/{session_id}/messages` | Live (SSE) |
| `POST` | `/sessions/{session_id}/cancel` | Planned |

---

## Live endpoints

### `GET /health`

Liveness check.

### `GET /skills?session_id=<session-id>`

Returns an array of skill names and descriptions from the original project’s `.agents/skills` directory. If that directory is absent, the response is an empty array.
The session ID selects the original project. A missing skills directory returns
an empty array.

```json
[{"name":"explain-concept","description":"Explain a technical concept in plain language with a concrete example."}]
```

**Response `200`**

```json
{ "status": "ok" }
```

---

### `POST /workspaces/inspect`

Inspect a local Git repository without changing files, creating a session or creating a worktree.

**Request**

```json
{ "path": "/path/to/project" }
```

`path` is required (1–4096 characters). Relative paths resolve against the server's working directory; `~` is expanded. Selecting a subdirectory inspects the entire containing repository.

**Response `200`**

```json
{
  "path": "/path/to/project",
  "repository_root": "/path/to/project",
  "head": "0123456789abcdef0123456789abcdef01234567",
  "staged": ["src/staged.py"],
  "unstaged": ["src/edited.py"],
  "untracked": ["new-file.txt"],
  "dirty": true
}
```

`head` is the full current HEAD commit ID, or `null` for a repository without commits. Paths are relative to the repository root. A file can appear in both staged and unstaged lists. Renames report the destination path. Ignored files are excluded. `dirty` means at least one of these lists is nonempty; it does not indicate ignored-file presence. Inspection is a point-in-time observation, not authorization or a reservation of repository state.

**Errors:** `400` invalid/non-directory path, non-Git repository or Git inspection failure; `408` Git command timeout (10 seconds per command); `413` inspection output exceeds 2 MB per stream; `422` invalid request body; `503` Git unavailable.

**UI integration:** workspace selection opens the workspace settings dialog and automatically inspects the path, displaying the baseline commit, change counts and expandable file lists. Inspection failures are displayed there. For a dirty repository, the user must explicitly acknowledge exclusion of staged, unstaged and untracked changes. “Start from this commit” sends the displayed SHA to session creation. Recheck refreshes inspection and clears acknowledgment. Repositories without a commit cannot start a workspace session.

---

### `PATCH /sessions/{session_id}/model`

Set the model stored for this session. Currently only
`LiquidAI/lfm2.5-1.2b-instruct:latest` is supported. New queries use that model; existing
conversation messages remain in the session. The previous context snapshot is
cleared because it was measured for the old model. The request is rejected with
`409` while a query is running, and returns `404` for a missing session.

**Request**

```json
{ "model": "LiquidAI/lfm2.5-1.2b-instruct:latest" }
```

**Response `200`**: the updated session object, including the selected `model`.

---

### `POST /sessions`

Create a session and persist it in a JSONL transcript. With `repo`, create a detached, session-specific Git worktree from the exact inspected commit; tools operate in that directory, not the original working folder. Without `repo`, create a model-only session with no workspace tools.

**Request body**

```json
{
  "repo": "/path/to/project",
  "baseline_sha": "0123456789abcdef0123456789abcdef01234567",
  "exclude_local_changes": true,
  "model": "LiquidAI/lfm2.5-1.2b-instruct:latest"
}
```

| Field | Type | Required | Notes |
|-------|------|----------|-------|
| `repo` | string \| null | no | Source repository path. Subdirectory selections normalize to the repository root; the entire repository is checked out. |
| `baseline_sha` | string \| null | with `repo` | Full lowercase 40- or 64-character commit SHA from inspection. Must identify an available commit object; branches, abbreviated SHAs and blob IDs are rejected. |
| `exclude_local_changes` | boolean | no | Defaults to false, no coercion. Required true if the backend detects staged, unstaged or untracked changes. Approval applies to excluding local changes when starting from this requested commit. |
| `provider` | string \| null | no | `ollama`, `openrouter`, or `deepseek`. Defaults to `HARNESS_PROVIDER` or Ollama. |
| `model` | string \| null | for explicit cloud selections | Exact provider model ID, including any namespace or suffix. When the provider is omitted, `HARNESS_MODEL` can supply the model ID. |

`baseline_sha` and exclusion approval cannot be supplied without `repo`. The backend reinspects the source and validates the commit. It uses the supplied SHA even if HEAD has advanced since inspection; it never silently substitutes a newer HEAD. Local changes and ignored files are not copied. Uninitialized submodules and external dependencies need separate setup; submodules are not recursively checked out.

**Response `201`**

```json
{
  "id": "8f3c…",
  "messages": [],
  "created_at": "2026-12-08T05:30:00+00:00",
  "updated_at": "2026-12-08T05:30:00+00:00",
  "model": "LiquidAI/lfm2.5-1.2b-instruct:latest",
  "workspace": "/absolute/state/workspaces/8f3c…",
  "source_repo": "/path/to/project",
  "baseline_sha": "0123456789abcdef0123456789abcdef01234567",
  "input_tokens": 0,
  "output_tokens": 0,
  "total_tokens": 0
}
```

**Errors**

| Status | When |
|--------|------|
| `400` | Invalid/non-Git source, unavailable/non-commit SHA, Git operation failure |
| `409` | Repository has no commits, local changes require confirmation, or destination already exists |
| `408` / `413` / `503` | Git timeout, bounded output exceeded, or Git unavailable |
| `422` | Missing/malformed baseline, invalid approval type, or baseline/approval without repo |
| `500` | Storage or cleanup failure; no fallback to the source workspace |

Dirty-state conflict:

```json
{
  "detail": {
    "error": "local_changes_require_confirmation",
    "message": "Local changes exist. Inspect again and confirm their exclusion before starting."
  }
}
```

**Storage and lifecycle:** Session metadata and conversation history are replayed from the transcript. New worktrees live under `HARNESS_WORKSPACE_ROOT`, defaulting to `worktrees/` in the application data directory, named by session UUID. Use a writable location outside source repositories when configuring deployments. Creation/checkout or session-save failure attempts to remove the newly created worktree and its Git registration; cleanup failures are surfaced. Deleting chat history retains its working copy, matching existing file-preservation behavior; automatic workspace disposal is not implemented yet.

Repository hooks, filesystem monitors and configured clean/smudge/process filters are disabled for inspection and workspace creation. Repositories that rely on content-transforming filters (such as Git LFS) may need separate setup; this step does not fetch external objects. Worktrees share Git metadata with the original repository; this is working-copy separation, not an OS sandbox. No agent write or shell execution tools are enabled by this endpoint.

**curl** — inspect first, then submit the exact SHA. Set approval only after reviewing the exclusion notice:

```bash
INSPECTION=$(curl -fsS -X POST http://127.0.0.1:8000/workspaces/inspect \
  -H 'content-type: application/json' -d '{"path":"/path/to/project"}')
SHA=$(printf '%s' "$INSPECTION" | jq -r .head)
jq -n --arg repo /path/to/project --arg sha "$SHA" \
  '{repo:$repo,baseline_sha:$sha,exclude_local_changes:false,model:"LiquidAI/lfm2.5-1.2b-instruct:latest"}' | \
  curl -fsS -X POST http://127.0.0.1:8000/sessions \
    -H 'content-type: application/json' --data-binary @-
```

---

### `GET /sessions/{session_id}`

Fetch a persisted session (metadata + messages).

**Response `200`** — same `Session` shape as create.

**Errors**

| Status | When |
|--------|------|
| `404` | Unknown `session_id` |

**curl**

```bash
curl -s http://127.0.0.1:8000/sessions/<session_id>
```

---

## Session object (shared)

| Field | Type | Notes |
|-------|------|-------|
| `id` | string | UUID |
| `messages` | Message[] | Ordered history (`user` / `assistant` / `tool` / `system`) |
| `created_at` | datetime (UTC) | |
| `updated_at` | datetime (UTC) | Bumped on append / usage |
| `model` | string \| null | Provider/model label |
| `workspace` | string \| null | Absolute working directory for tools; managed worktree for new repository sessions |
| `source_repo` | string \| null | Original repository root; null for legacy/model-only sessions |
| `baseline_sha` | string \| null | Exact worktree starting commit; null for legacy/model-only sessions |
| `input_tokens` | int | Cumulative; `0` until providers report usage |
| `output_tokens` | int | Cumulative |
| `total_tokens` | int | Computed: `input_tokens + output_tokens` |

### Message

| Field | Type | Notes |
|-------|------|-------|
| `role` | `user` \| `assistant` \| `tool` \| `system` | |
| `content` | string | May be empty on tool-only assistant turns |
| `name` | string \| null | Tool name on `tool` turns |
| `tool_calls` | ToolCall[] | On assistant turns |
| `created_at` | datetime (UTC) | |

### ToolCall

| Field | Type |
|-------|------|
| `id` | string |
| `name` | string |
| `arguments` | object |

---

## Live streaming

### `POST /sessions/{session_id}/messages` — **Live**

Append a user message, run `AgentRuntime`, stream progress over **SSE**.

Optionally include `skill_name` alongside `content` to load a registered skill
before the first model call for the turn. Requests that omit it use the normal
agent loop.

```json
{"content":"Explain caching.","skill_name":"explain-concept"}
```

Uses the session's provider and model ID.

| Provider | Backend environment | Example model ID |
|---|---|---|
| Ollama | `OLLAMA_HOST`, default `http://localhost:11434` | `LiquidAI/lfm2.5-1.2b-instruct:latest` (default) |
| OpenRouter | `OPENROUTER_API_KEY` | The exact ID of a reasoning-enabled model and route that supports the requested capabilities |
| DeepSeek | `DEEPSEEK_API_KEY` | `deepseek-flash` |

For local testing, add `OPENROUTER_API_KEY` or `DEEPSEEK_API_KEY` to the
repository-root `.env` file. The cloud adapters read it when constructed.
An exported environment variable takes precedence over the file.

To make a cloud provider the default for new chats, add a provider and model ID
to the same `.env` file. OpenRouter requires the exact model ID from its catalog.

```dotenv
HARNESS_PROVIDER=deepseek
HARNESS_MODEL=deepseek-flash
```

New chats use these defaults when the request omits the provider and model.
Existing chats keep their saved selection. API callers can also select a provider
and model explicitly, for example `{"provider":"deepseek","model":"deepseek-flash"}`.

Cloud generation streams assistant text and proposes complete tool calls. Each
completed assistant message carries the provider-reported input and output
token counts when available. Before generation, the adapters estimate the
serialized prompt, including tool schemas and replay data. When capacity is
known, a request that exceeds the estimated budget pauses before generation.
Cloud compaction is unavailable.

Both adapters request thinking by default. Continuation data is stored in
the local session transcript for replay and excluded from session API responses
and SSE. For schema-validated extraction from Python, use
`generate_structured(messages, Schema, model=...)`. The result contains the
validated value and provider-reported usage. OpenRouter uses JSON Schema mode
on compatible routes. DeepSeek uses JSON mode with local schema validation.
`generate` and `estimate_prompt` likewise accept a per-call model override.

Workspace tools use `session.workspace` as their root. New repository sessions
use a managed worktree. `source_repo` identifies the original repository.

| Tool | Availability and behavior |
|---|---|
| `git_status` | Workspace sessions. Reports staged, unstaged, and untracked paths. Narrow `path` if the result is truncated. |
| `git_show` | Workspace sessions. Inspects an available commit or a tracked file at a revision. |
| `apply_patch` | Managed repository sessions. Applies a unified diff inside the session worktree. |
| `run_check` | Managed repository sessions with host-configured checks. Runs a named check and reports its exit code, bounded output, and timeout status. |

Set `HARNESS_RUN_CHECKS` in the API server environment to a JSON object keyed
by the canonical absolute path of each trusted source repository. Each value
maps check names to argument arrays with an absolute executable path.

```json
{"/absolute/path/to/repo": {"tests": ["/absolute/path/to/python", "-m", "pytest", "-q"]}}
```

Only configure repositories where the operator trusts execution of both
repository code and agent edits. Checks run in the session worktree under the
API server's OS account. The subprocess environment is reduced to `PATH`.
Repository code can still access resources available to that account.

**Paginated directory listing**

`list_files` accepts optional `path` (default `"."`), `offset` (nonnegative integer,
default `0`) and `limit` (integer `1`–`100`, default `100`). It returns
`{"entries":["src/","README.md"],"next_offset":2}` when further entries exist.
Pass `next_offset` as the next call's `offset` with the same path; `null` means
there are no further eligible entries. Entries are ordered by case-insensitive
name with an exact-name tiebreak, and directories retain a trailing slash.
Outside-workspace symlinks are omitted and do not consume offsets. Workspace
changes between calls can shift offsets. This replaces the previous bare-list
result. Output is bounded to one page; sorting still enumerates the directory.

**Targeted repository reads**

`search_files` accepts `offset` (nonnegative integer, default `0`) and
`max_matches` (page size, `1`–`50`, default `50`), along with `pattern` and
optional `path`. Its result is an object:

```json
{
  "matches": [{"path": "src/example.py", "line": 12, "text": "def example():"}],
  "next_offset": 1,
  "files_truncated": 0
}
```

For a page size of 1 with further matches, the example above returns offset 1.
`next_offset` equals the supplied
`offset` plus the number of returned matches. Pass it as the next call's `offset`
with the same pattern and path. `next_offset: null` means no more matches in the
searchable prefixes. Ordering is deterministic by file path, then line number.
Offset pagination rescans earlier matches; changes to workspace contents between
calls can shift results. `files_truncated` counts visited files exceeding the
50,000-byte per-file scan cap, including files visited for lookahead; it is not a
whole-workspace count. Search results previously returned a bare list; consumers
must now read the `matches` field.

`read_file` accepts optional inclusive, 1-based `start_line` and `end_line`.
Omit `start_line` to begin at line 1; omit `end_line` to continue toward EOF.
For example, `{"path":"src/example.py","start_line":100,"end_line":150}`
requests lines 100–150. The existing `max_bytes` (`1`–`50,000`) still caps the
selected content, and a truncation notice indicates when the range exceeds it.
The tool returns text. Reversed line ranges produce `invalid_arguments`.
Line arguments must be integers from `1` to `1,000,000`; a start beyond EOF
returns an empty string. Lines are separated by LF, with CRLF preserved.
Earlier lines are scanned with bounded buffers rather than loaded into memory,
so locating late lines can read more bytes than the selected-content cap.


**Request body**

```json
{ "content": "What files are in the workspace?" }
```

| Field | Type | Required | Notes |
|-------|------|----------|-------|
| `content` | string | yes | Non-empty after trim |

**Response:** `200` with `Content-Type: text/event-stream`  
(Implemented as Starlette `StreamingResponse` with SSE framing: `event:` + `data:` lines.)

**Busy policy (v1):** if a run is already active for this session → `409` JSON `{ "detail": { "error": "run_in_progress" } }` (not an SSE body).

**Errors (non-SSE JSON)**

| Status | When |
|--------|------|
| `400` | Empty `content` |
| `404` | Unknown session |
| `409` | Run already in progress |

After a successful accept, the user message is appended and persisted before the stream starts. On stream completion the updated session (including tool/assistant turns) is saved again.

#### SSE events

| Event | `data` payload | When |
|-------|----------------|------|
| `run_started` | `{ "run_id", "session_id" }` | Run accepted |
| `thinking` | `{ "delta" }` (or legacy `{ "text" }`) | Streamed model thinking tokens (`think: true`) |
| `tool_call` | `{ "id", "name", "arguments" }` | Tool proposal |
| `tool_result` | `{ "tool_call_id", "name", "result", "error" }` | Registry finished (`result` or `error` may be null) |
| `assistant` | `{ "delta" }` while streaming; `{ "content" }` when complete | Final answer tokens / full text (no tool_calls) |
| `done` | `{ "run_id", "status": "ok" \| "error" }` | Run finished |
| `error` | `{ "message" }` | Fatal failure during the run (still followed by `done`) |

**Wire format example**

```text
event: run_started
data: {"run_id":"…","session_id":"…"}

event: tool_call
data: {"id":"call_1","name":"list_files","arguments":{"path":"."}}

event: tool_result
data: {"tool_call_id":"call_1","name":"list_files","result":["README.md",…],"error":null}

event: assistant
data: {"content":"Finished. Tool reported: …"}

event: done
data: {"run_id":"…","status":"ok"}
```

**curl** (prints the event stream)

```bash
SID=$(curl -s -X POST http://127.0.0.1:8000/sessions \
  -H 'content-type: application/json' \
  -d '{"repo":"/path/to/project","baseline_sha":"<full inspected commit SHA>","exclude_local_changes":false,"model":"LiquidAI/lfm2.5-1.2b-instruct:latest"}' | jq -r .id)

curl -N -X POST "http://127.0.0.1:8000/sessions/$SID/messages" \
  -H 'content-type: application/json' \
  -d '{"content":"What files are here?"}'
```

**UI mapping**

| SSE event | UI surface |
|-----------|------------|
| `thinking` | Collapsible thinking block |
| `tool_call` | Tool call chip / JSON args |
| `tool_result` | Tool result / error block |
| `assistant` | Markdown assistant bubble |
| `done` / `error` | Clear busy; enable Send |

---

## Planned endpoints

### `POST /sessions/{session_id}/cancel` — **Planned**

Request cooperative cancel of the active run. UI Stop button should call this.

---

## UI integration checklist

1. On workspace selection, New Chat or model change: inspect the source repository, show the commit and local changes, then `POST /sessions` with `{ repo, baseline_sha, exclude_local_changes, model }`. Require acknowledgment for dirty repositories. Store the returned session and its provenance. Initial bootstrap and replacement after deleting the last chat use model-only sessions until the user selects a baseline.
2. On load/select: `GET /sessions/{id}` to hydrate transcript.
3. On Send: `POST /sessions/{id}/messages` → consume SSE events into transcript.
4. On Stop: `POST /sessions/{id}/cancel` (when implemented).
5. On message `409`: show “run in progress”. On session-creation dirty-state `409`: keep the dialog open, recheck the repository and request exclusion acknowledgment.
6. Dev: Vite proxies `/api` → `:8000`; CORS allows `http://127.0.0.1:5173` / `localhost:5173`. Optional `VITE_API_BASE`.

---

## Changelog

| Date | Change |
|------|--------|
| 2026-04-07 | Initial doc: live `/health`, `POST/GET /sessions` (SQLite); planned messages SSE + cancel |
| 2026-04-07 | Live `POST /sessions/{id}/messages` SSE (`run_started`, `thinking`, `tool_call`, `tool_result`, `assistant`, `done`, `error`) |
| 2026-04-07 | Docs aligned with StreamingResponse SSE framing, model selection table, wire-format example |
| 2026-04-07 | UI wired to live API; CORS + Vite `/api` proxy; CLI removed — entry is `uv run harness` / `python -m harness.api` |
| 2026-04-07 | Ollama `stream`+`think`: SSE `thinking.delta` / `assistant.delta` for live UI thinking + answer tokens |

### Model step budget

`POST /sessions/{id}/messages` accepts `max_steps`, a positive integer (default
20), alongside `content`. One step is one model invocation; multiple tool calls
in that response still use one step. The budget resets for each user turn.

A final answer on the last step completes normally. If that step instead requests
tools, none of those tools execute. The server emits `budget_exhausted` with
`reason: "max_steps"`, `steps_used`, `max_steps`, `message`, and
`skipped_tool_calls` (each containing `id`, `name`, `arguments`), followed by
`done` with `status: "budget_exhausted"`.

The assistant proposal is persisted with `skipped_tool_calls` and
`stop_reason: "budget_exhausted"`, separate from executable `tool_calls`, so the
next turn has no unanswered tool requests. A separate assistant notice explains
which calls were not executed; the UI displays it live and after session reload.
No `tool_call` or `tool_result` events are emitted for skipped proposals.
This bounds model invocations, not tool batch size or wall-clock duration.

#### Why model steps, rather than per-tool quotas?

A cap on a tool name can block legitimate work such as reading many different
files. Switching tools or changing arguments can also disguise a stuck loop.
Per-tool quotas may supplement a run budget, but do not replace it. Repeated
identical calls are a possible no-progress signal, with the caveat that workspace
changes can make a repeated call useful.

The default of 20 model steps is provisional; tune it from measured tasks.
Follow-up work includes enforceable per-tool execution deadlines, cancellation
of running work, and tool-count/batch limits. The overall run deadline is
implemented below. Stopping a wait is not equivalent to terminating a tool.


### Overall run deadline

`POST /sessions/{id}/messages` also accepts `max_run_seconds`, a positive finite
number of seconds (default **300**, provisional). For example:

```json
{"content": "Explain this repository", "max_steps": 20, "max_run_seconds": 60}
```

A single monotonic deadline starts when runtime execution begins, covers all
model calls and tool executions together, and resets for each new user turn.
Whichever budget is reached first stops the loop. Model/client setup, database
persistence and network delivery overhead are outside this runtime budget.

On expiry, the runtime stops waiting and emits `run_timeout`, followed by `done`
with `status: "run_timeout"`. Its payload contains `reason: "max_run_seconds"`,
`max_run_seconds`, `steps_used`, `message`, `skipped_tool_calls`, and
`in_flight_tool_call` (or null). An assistant notice with
`stop_reason: "run_timeout"` is persisted and displayed live and after reload.
Unstarted proposals are recorded separately, without being executed. Late
responses cannot append to the transcript, emit tokens, or launch further calls.

**Cancellation boundary:** arbitrary synchronous Python functions cannot safely
be killed by a deadline. A daemon operation thread allows orchestration/SSE to
finish promptly even if a model or tool blocks. Token callbacks abort cooperative
model streaming; this does not guarantee remote inference has stopped. An
in-flight tool receives an `outcome_unknown` error observation; it may still
finish and have effects. Its underlying thread is not forcibly terminated. The
API retains the session's busy lock (409 on another message) and model client
until that operation actually finishes. Do not blindly retry an uncertain action.
A stuck operation can keep its session locked indefinitely. Hard cancellation
requires an interruptible provider/tool or isolated process executor; per-tool
timeouts and process termination remain follow-up work.


### `DELETE /sessions/{session_id}`

Permanently deletes a session and its persisted conversation. Workspace files
are unaffected. Returns **204 No Content** on success, **404** if missing, and
**409** with `detail: {"error": "run_in_progress"}` while a run or an in-flight
operation is still finishing. The store's deletion and run claim share a lock,
so an overlapping message cannot resurrect a session deleted before its claim.

The sidebar trash action opens a confirmation dialog, calls this endpoint, and
removes the chat from browser history only after success. Deleting the active
chat selects another; deleting the last chat opens a fresh empty session. Errors
leave the original chat visible. Another client's prior deletion (404) is treated
as locally complete. Running chats cannot be deleted from the UI.

### `POST /sessions/{session_id}/clear`

Clears the session's conversation history while retaining the session record,
model selection, and workspace. The endpoint atomically replaces that session's
`transcript.jsonl` with a fresh session record. The saved context and cumulative
token usage reset along with conversation history. The browser's
`/clear` slash command asks for confirmation before calling this endpoint; it
is not sent to the model.

Returns the updated session (**200**), **404** if the session does not exist,
and **409** with `detail: {"error": "run_in_progress"}` while a run or
in-flight operation is finishing. The endpoint serializes the operation against
in-process run claims.

### Token usage

Ollama's terminal `prompt_eval_count` and `eval_count` become each assistant
message's `usage.input_tokens` and `usage.output_tokens`. No character-based or
other token estimates are used. A missing count is null; a reported zero stays 0.

The last assistant message of a turn also stores `run_usage`, aggregating all
model invocations in that turn. The SSE `done` payload includes the same `usage`
object so the client can display counts immediately, even before a session
refresh. Input counts include history resent on each model call. Output counts
follow the provider's accounting, including any thinking tokens it counts.

Usage objects include `total_tokens`, `partial`, and `complete`. If some calls or
counts are unreported (including interrupted/failed model calls), available sums
are lower bounds and `complete` is false. The UI shows partial values with ≥,
and shows `Tokens unavailable` when no counts were reported. Previously saved
turns have no usage metadata and cannot be backfilled accurately.

Session input/output/total fields accumulate reported counts across turns; they
are sums of known usage, not proof that all historical usage was reported.
Completed calls' counts and partial transcripts are saved even when a later
model invocation fails. Late responses after a deadline are not applied.


### `GET /models/context?model=...`

Reads Ollama `/api/ps` and `/api/show` without loading or reconfiguring the model.
Returns `model`, `active_context_length`, `model_context_length`, and `status`
(`loaded`, `not_loaded`, or `unavailable`). An active allocation comes only from
the matching loaded model in `/api/ps`. The model file's metadata is separate;
it is never substituted for an unknown active allocation. Upstream failure
returns 502 when neither endpoint supplies usable information.

The context meter prefers the session's persisted `context` snapshot, updated live
by `context_updated` SSE events. Preflight snapshots count the fully rendered next
request using the model tokenizer. `last_call` snapshots use the latest model
call's input plus output. Neither uses cumulative session usage. Sessions without
a snapshot retain the previous last-call estimate. Hover/focus also shows the
80% input threshold and cumulative session usage.

### Context preflight and compaction-needed events

Every API model invocation requests `options.num_ctx = 32768` and
`options.num_predict = 4096`, with `truncate: false` and `shift: false`. Before
inference, the adapter requests `_debug_render_only: true`, verifies the loaded
allocation through `/api/ps`, and counts the rendered prompt with the pinned
Liquid tokenizer. The count includes system messages, roles, tools, arguments and
results as rendered by Ollama. A smaller active allocation wins over the requested
window. This relies on Ollama's debug-render facility, verified locally on 0.40.16.
Missing rendering/counting/capacity information stops the run with an SSE error;
there is no character-based fallback.

`context_updated` carries a `ContextSnapshot`: model, requested/effective window,
input/output/used counts, occupancy percentage, threshold, maximum input, measurement stage, and compaction state/reason. The snapshot
is recorded in JSONL before UI delivery.
Every real response's reported prompt count is compared to preflight; a mismatch
or missing count stops processing before tool execution.

Before generation, the runtime emits `compaction_required` when
the rendered input exceeds 80% of the effective window. At a 32768-token
allocation, 26215 input tokens trigger compaction and 26214 is the largest
permitted input. The generation cap is independent of this decision.
After generation, actual output is recorded in the last-call measurement.
The event includes the context snapshot, a visible `message`, and a
`terminal` flag. Checks repeat inside tool loops after each tool batch completes.

When compaction can be attempted, the runtime emits `compaction_started` and
summarizes a prefix of completed older turns. The `compaction_completed` event
carries the persisted summary and its cutoff. The runtime rebuilds the prompt
from the summary and the remaining messages, then checks it again. If it fits,
the same run resumes with the remaining model steps and time budget. The full
transcript remains available.

If no complete prefix fits or summarization fails, `compaction_failed` carries
the reason. If the rebuilt prompt still exceeds the threshold, the runtime emits
a terminal `compaction_required` event. These stops use
`done.status: "compaction_required"`.

`POST /sessions/{session_id}/compact` runs compaction on demand, including below
the automatic trigger. The request has no body. It returns `success: true`,
`before` and `after` context snapshots from rendered prompts, the structured
`summary`, and the updated `session`. An active run returns 409. A session with
no eligible completed prefix returns 422. The desktop `/compact` command shows
the before and after input counts without submitting a user message.

Tokenizer support is deliberately limited to the currently validated local
LiquidAI/LFM2.5-1.2B-Instruct GGUF digest. Other models or changed artifacts fail
explicitly until their tokenizer/template compatibility is validated. The pinned
Hugging Face tokenizer is downloaded on first use and cached outside the project.
See `src/harness/memory/context_config.py` for the artifact revision and digest.

Local checks on 2026-12-08 confirmed 32768 active tokens. Counts matched provider
usage at 669/678 tokens for text/Unicode prompts and 1425/1454 tokens with file-tool
schemas and a Unicode tool-result exchange. A render-only 41416-token prompt was
identified for compaction without generation. GGUF metadata still advertises
128000; it is not used as the supported ceiling. The [LiquidAI model card](https://huggingface.co/LiquidAI/LFM2.5-1.2B-Instruct)
documents 32768, and Ollama describes active allocation in its
[context length guide](https://docs.ollama.com/context-length).


### `GET /sessions/{session_id}/context`

Returns saved session usage and the latest preflight decision. The endpoint
replays the saved transcript and works with Ollama stopped.

```json
{
  "context_window": 32768,
  "cumulative_input_tokens": 42000,
  "cumulative_output_tokens": 1200,
  "model": "LiquidAI/lfm2.5-1.2b-instruct:latest",
  "compaction_suggested": false
}
```

`context_window` is the effective capacity last verified for the model.
Cumulative counts include all reported calls in the session and can exceed the
capacity of a single call. `compaction_suggested` reflects the latest saved
decision. The next rendered prompt is checked again before any generation.
Without a saved measurement, the window and suggestion are `null`. A missing
session returns HTTP 404.
