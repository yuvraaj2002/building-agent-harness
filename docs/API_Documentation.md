# Harness HTTP API

Contract for wiring the React `ui/` to the Python FastAPI bridge.  
Keep this file updated as endpoints land. Design context: [ui-sse-bridge-plan.md](./ui-sse-bridge-plan.md).

**Base URL (local):** `http://127.0.0.1:8000`  
**Start server:** `uv run harness serve`  
**Interactive docs:** `http://127.0.0.1:8000/docs`  
**SQLite default:** `.harness/sessions.db` (override with `HARNESS_DB_PATH`)

---

## Status legend

| Status | Meaning |
|--------|---------|
| **Live** | Implemented and tested |
| **Planned** | Specified for UI integration; not implemented yet |

---

## Live endpoints

### `GET /health`

Liveness check.

**Response `200`**

```json
{ "status": "ok" }
```

---

### `POST /sessions`

Create a new session and persist it in SQLite.

**Request body**

```json
{
  "repo": "fixtures/calculator",
  "model": "qwen3:4b"
}
```

| Field | Type | Required | Notes |
|-------|------|----------|-------|
| `repo` | string \| null | no | Workspace root (same idea as CLI `--repo`). Must exist as a directory if set. |
| `model` | string \| null | no | Label stored on the session (e.g. `qwen3:4b`, `fake-model`). |

**Response `201`** — full `Session` object:

```json
{
  "id": "8f3c…",
  "messages": [],
  "created_at": "2026-04-07T05:30:00+00:00",
  "updated_at": "2026-04-07T05:30:00+00:00",
  "model": "qwen3:4b",
  "workspace": "/abs/path/to/fixtures/calculator",
  "input_tokens": 0,
  "output_tokens": 0,
  "total_tokens": 0
}
```

**Errors**

| Status | When |
|--------|------|
| `400` | `repo` set but not a directory |

**curl**

```bash
curl -s -X POST http://127.0.0.1:8000/sessions \
  -H 'content-type: application/json' \
  -d '{"repo":"fixtures/calculator","model":"qwen3:4b"}'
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
| `workspace` | string \| null | Absolute repo path when set |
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

## Planned endpoints (UI bridge)

### `POST /sessions/{session_id}/messages` — **Planned**

Append a user message, run `AgentRuntime`, stream progress over **SSE**.

**Request body (planned)**

```json
{ "content": "What files are in the workspace?" }
```

**Response:** `text/event-stream`

**Busy policy (v1):** if a run is already active for this session → `409` with `{ "error": "run_in_progress" }`.

#### SSE events (planned)

| Event | `data` payload (sketch) | When |
|-------|-------------------------|------|
| `run_started` | `{ "run_id", "session_id" }` | Run accepted |
| `thinking` | `{ "text" }` or `{ "delta" }` | Model reasoning (when available) |
| `tool_call` | `{ "id", "name", "arguments" }` | Tool proposal |
| `tool_result` | `{ "tool_call_id", "name?", "result?", "error?" }` | Registry finished |
| `assistant` | `{ "content" }` or `{ "delta" }` | Answer text |
| `done` | `{ "run_id", "status": "ok" \| "cancelled" }` | Run finished |
| `error` | `{ "message" }` | Fatal failure |

**UI mapping**

| SSE event | UI surface |
|-----------|------------|
| `thinking` | Collapsible thinking block |
| `tool_call` | Tool call chip / JSON args |
| `tool_result` | Tool result / error block |
| `assistant` | Markdown assistant bubble (stream if deltas) |
| `done` / `error` | Clear busy; enable Send |

---

### `POST /sessions/{session_id}/cancel` — **Planned**

Request cooperative cancel of the active run. UI Stop button should call this.

---

## UI integration checklist

1. On “New session”: `POST /sessions` with `{ repo, model }` → store `id`.
2. On load/select: `GET /sessions/{id}` to hydrate transcript.
3. On Send: `POST /sessions/{id}/messages` → consume SSE events into transcript (when implemented).
4. On Stop: `POST /sessions/{id}/cancel` (when implemented).
5. On `409`: keep Send disabled / show “run in progress”.
6. Dev: point Vite proxy or `VITE_API_BASE` at `http://127.0.0.1:8000`; CORS may be added when the UI is wired.

---

## Changelog

| Date | Change |
|------|--------|
| 2026-04-07 | Initial doc: live `/health`, `POST/GET /sessions` (SQLite); planned messages SSE + cancel |
