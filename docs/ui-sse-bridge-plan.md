# Harness UI → Python runtime over SSE

Status: implemented. React is the client; `AgentRuntime` owns the orchestration
loop. Ollama is the application model provider. See
[Scalar API reference](http://127.0.0.1:8000/scalar) for the running backend's contract.

```text
React → POST /sessions/{id}/messages → FastAPI → AgentRuntime
                                          ↑       ↕
                                      event queue Ollama + ToolRegistry
                                          ↓
React ← SSE events ← StreamingResponse
```

## Live behavior

- `POST /sessions` creates a JSONL-backed session with a workspace and model.
- `GET /sessions/{id}` restores its metadata and conversation.
- `POST /sessions/{id}/messages` accepts user content and optional `max_steps`
  and `max_run_seconds`, then streams a response using fetch (POST SSE).
- The runtime sends history to Ollama, executes registered tool requests, and
  appends their observations before calling the model again.
- Thinking and answer chunks are separate events. Tool calls and results have
  their own events. A terminal `done` event distinguishes normal completion,
  errors, exhausted model steps, and run timeouts.
- One run per session: overlapping messages receive 409. A deadline that leaves
  an operation finishing keeps the session locked until that operation exits.
- The UI displays real responses and tool output; no application demo provider
  or client-side model simulation is exposed.

## Verification

Test-only model responses and HTTP transports cover normal replies, tool
exchanges, provider errors, skipped proposals, deadlines, and busy sessions.
Production and manual UI testing use an installed tool-capable Ollama model.

## Still pending

- Server cancellation endpoint and interruptible tool execution. The UI's
  disconnect action stops reading the stream; it does not cancel the server.
- A session-list endpoint; the UI currently restores IDs saved in its browser.
- Optional queued requests and additional provider adapters, when justified.
