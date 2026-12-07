# Harness UI

A React + TypeScript workspace for the local agent runtime. The interface uses
real FastAPI sessions and POST SSE streams; it has no seeded transcripts or files.

## Run

From the repository root, start the API:

```bash
uv run harness
```

In another terminal:

```bash
cd ui
npm install
npm run dev
```

Open http://127.0.0.1:5173. Vite proxies `/api` to `127.0.0.1:8000`.
`VITE_API_BASE` overrides that URL; `VITE_HARNESS_MODEL` changes the initial model
(default `qwen3:4b`). Configure the workspace path and run budgets in Settings.
Choose the model directly in the composer. Ollama must be running with the chosen
model installed.

## Features

- Responsive desktop sidebar and mobile drawer; light/dark themes.
- Real session history restored by saved IDs, with the last active chat restored.
  The API has no list-sessions endpoint, so discovery is limited to this browser.
- Streaming answers/thinking, expandable tool arguments/results, and copyable code.
- Per-message model-step and time budgets, with distinct stop notices.
- Composer context meter with the last measured input/output footprint against
  the active Ollama allocation. Hover/focus shows details and cumulative session
  usage separately; unmeasured/unloaded capacities stay unknown.
- Provider-reported input/output/total tokens below each completed turn, summed
  across its model calls. Partial and unavailable usage are labelled explicitly.
- Workspace and model changes start a new chat; budget changes keep the current one.
- Delete a chat using its sidebar trash action and confirmation dialog. Active
  runs block deletion; deleting the last chat opens a fresh one.
- Search chats with Cmd/Ctrl+K; new chat with Cmd/Ctrl+Shift+O.
- Enter sends; Shift+Enter adds a line; IME composition does not submit.

The disconnect button stops reading the stream. It does **not** cancel server
execution; the existing API has no cancel endpoint. A deadline may also leave an
operation finishing in the background. The UI does not claim otherwise.

## Validation

```bash
npm run build
npm run lint
```

Browser smoke checks:

1. Start Ollama and select an installed tool-capable model in the composer. Ask it to
   list the workspace files and expand the tool activity to inspect real arguments
   and results. The response should finish and return to Ready.
2. Set model steps to 1. Send another prompt: the UI must say Step limit reached,
   list the unexecuted proposal, and show no successful tool execution for it.
3. Set a very short run deadline to exercise timeout notices (timing depends on
   the provider); check that failures never display as successful completion.
4. Change only a budget: the current chat should remain selected. Change model
   or workspace: a new chat should open. Reload to restore persisted messages.
5. Check dark mode, chat search, sidebar collapse, and a narrow mobile viewport.

## Desktop packaging

Keep React + Vite as the frontend. Tauri can wrap the built frontend later; it is
not an alternative UI framework. Desktop integration still needs explicit Python
backend lifecycle management, local endpoint configuration, and restricted native
capabilities. This change does not add a Rust shell or alter the Python APIs.
