# Plan: Connect Harness UI → Python runtime over SSE

Status: planned (execute step by step)  
Related: `ui/` (React shell), `src/harness/` (AgentRuntime, tools, Ollama/FakeModel), CLI remains an alternate front door.

## Goal

Wire the React agent harness UI to the real Python harness so a user can:

1. Pick a workspace / session
2. Enter a prompt
3. **Stream** live run events: model thinking, tool-call proposals, tool results, and the final (or partial) assistant response
4. Avoid overlapping runs: queue or reject new prompts while the current advance is in progress

**Hard rule:** do not reimplement the agent loop, tools, or models in JavaScript. The UI is a client; `AgentRuntime` stays the engine.

## Target architecture

```
React ui/  --POST + SSE-->  FastAPI bridge  -->  AgentRuntime.advance()
                               |                      |
                          session store          Model + ToolRegistry
                          + per-session queue    (FakeModel / Ollama)
```

```mermaid
sequenceDiagram
  participant UI as ReactUI
  participant API as FastAPI
  participant RT as AgentRuntime
  participant Model as Model
  participant Reg as ToolRegistry

  UI->>API: POST /sessions/{id}/messages
  API-->>UI: SSE stream open
  API->>RT: advance(session) with event sink
  loop until final reply
    RT->>Model: generate(messages)
    Model-->>RT: assistant Message
    alt has thinking chunks
      RT-->>API: thinking
      API-->>UI: event thinking
    end
    alt has tool_calls
      RT-->>API: tool_call
      API-->>UI: event tool_call
      RT->>Reg: execute(tool_call)
      Reg-->>RT: ToolResult
      RT-->>API: tool_result
      API-->>UI: event tool_result
    else no tool_calls
      RT-->>API: assistant
      API-->>UI: event assistant
    end
  end
  API-->>UI: event done
```

## Transport choice: SSE first

| Option | Use |
|--------|-----|
| **SSE / fetch stream (preferred v1)** | Server → browser live events after each user message |
| WebSocket | Better later for bidirectional cancel/ping; not required for v1 |
| Plain REST only | Too coarse; UI would poll or wait for the full turn |

**v1 flow**

1. `POST /sessions/{id}/messages` with JSON `{ "content": "..." }`
2. Response is `text/event-stream` (or a single streaming HTTP body with NDJSON — pick one and stick to it; prefer SSE `event:` + `data:`)
3. Optional cancel: `POST /sessions/{id}/cancel`

## SSE event types

Stable event names the UI can switch on:

| Event | Payload (sketch) | When |
|-------|------------------|------|
| `run_started` | `{ run_id, session_id }` | Run accepted |
| `thinking` | `{ text }` or `{ delta }` | Model reasoning (if provider supplies it) |
| `tool_call` | `{ id, name, arguments }` | Assistant proposed a tool |
| `tool_result` | `{ tool_call_id, result?, error?, name? }` | Registry finished execute |
| `assistant` | `{ content }` or `{ delta }` | Final or streaming answer text |
| `done` | `{ run_id, status: "ok" \| "cancelled" }` | Run finished |
| `error` | `{ message }` | Fatal run failure |

Notes:

- Today `OllamaModel` uses `stream: false` and `think: false`. Streaming + thinking require provider changes (later step).
- FakeModel can emit the same events synchronously so the UI can be wired before Ollama streaming exists.

## API surface (minimal)

| Method | Path | Role |
|--------|------|------|
| `POST` | `/sessions` | Create session; body may include `repo` / workspace path |
| `GET` | `/sessions/{id}` | Session metadata + message history |
| `POST` | `/sessions/{id}/messages` | Append user message; **start run; return SSE** |
| `POST` | `/sessions/{id}/cancel` | Request cancel of active run |
| `GET` | `/health` | Liveness |

Local-only first (`127.0.0.1`). Auth deferred.

## Concurrency / queue

**Per session** (not a single global lock):

1. **v1 (simplest):** one active run per session. If busy → `409 Conflict` with `{ "error": "run_in_progress" }`. UI disables Send (already has busy state).
2. **v2:** FIFO queue of pending user texts; when the current run ends, dequeue and start the next SSE run.
3. Never start two `advance()` loops on the same session at once (corrupts `Session.messages`).

Cross-session parallelism is allowed later; v1 may still serialize process-wide if that keeps the bridge simple.

## Runtime changes required

Today `AgentRuntime.advance()` returns `list[Message]` only after the turn completes. For SSE we need an **event sink**:

- Option A: `advance(..., on_event: Callable[[Event], None])`
- Option B: async generator `advance_events(...)` yielding typed events
- Option C: thin FastAPI wrapper that steps the loop itself (duplicates runtime — avoid)

Prefer **A or B on `AgentRuntime`** so CLI and API share one loop.

Also:

- Persist/tool-name on TOOL messages (already done)
- Map Ollama stream chunks → `thinking` / `assistant` deltas (later)
- Cancellation: cooperative flag checked between tool calls / between stream chunks

## UI changes required

- Replace client `scriptFor` / `fakeModel.ts` path in `useHarness` with API client
- Workspace picker → `repo` on session create or message
- Render SSE events into transcript blocks (thinking, tool call, tool result, assistant)
- Honor `409 busy` and `done` / `error`
- Keep theme/shell; types in `ui/src/types.ts` should stay aligned with harness message shapes

## Step-by-step work plan

Execute in order; do not skip the FakeModel bridge.

### Step 1 — Event contract + runtime sink

- Define a small Python event type (dataclass or pydantic) matching the SSE table
- Extend `AgentRuntime` to emit `tool_call`, `tool_result`, `assistant` (and later `thinking`) during `advance`
- Unit-test FakeModel path: events order is assistant(tool_calls) → tool_result → assistant(final)

### Step 2 — FastAPI app skeleton

- Add API package (e.g. `src/harness/api/` or `src/harness_api/`) with FastAPI
- `POST /sessions`, `GET /sessions/{id}`, `GET /health`
- In-memory session store keyed by id
- Dependency: existing `build_default_registry(workspace)`, FakeModel first

### Step 3 — SSE message endpoint (FakeModel)

- `POST /sessions/{id}/messages` → SSE stream of runtime events → `done`
- Per-session busy lock; return `409` if a run is active
- Manual check with `curl` / browser EventSource

### Step 4 — Point React UI at the API

- Dev proxy or CORS for `127.0.0.1`
- `useHarness.send` opens SSE / fetch stream and appends messages from events
- Remove or gate the client-side fake script loop
- Empty session + workspace selector wired to `repo`

### Step 5 — Cancel + clearer busy UX

- `POST /sessions/{id}/cancel`
- Cooperative cancel in runtime between steps
- UI Stop button calls cancel

### Step 6 — Ollama streaming

- `OllamaModel`: `stream: true`, accumulate tool_calls / content / thinking
- Emit `thinking` and `assistant` deltas over the same SSE channel
- Keep FakeModel for tests and offline UI

### Step 7 — Request queue (optional)

- Replace `409` with per-session FIFO of pending prompts
- UI shows “queued” vs “running”

### Step 8 — Harden

- Bound SSE timeouts, max event size, workspace path validation (same rules as CLI `--repo`)
- Structured logging / run_id in traces
- Document how to run API + UI together in README

## Out of scope (for this plan)

- WebRTC
- Rewriting tools in TypeScript
- Multi-user auth
- Replacing the CLI
- `apply_patch` / `run_tests` (separate tool milestones; bridge should not block on them)

## Done when

- From the React UI, a user message against a `--repo`-equivalent workspace streams tool calls and results from the real Python registry
- FakeModel path is fully automated under pytest
- Ollama path streams at least assistant text + tool events (thinking best-effort)
- Overlapping sends on one session are either rejected (`409`) or queued without corrupting session history

## Suggested next action

Start **Step 1** (runtime event sink + FakeModel unit tests), then **Step 2–3** so SSE works before touching React.
