# Harness UI

A React + TypeScript workspace for the local agent runtime. The interface uses
real FastAPI sessions and POST SSE streams; it has no seeded transcripts or files.

## Run

From the repository root, start the API:

```bash
uv run harness
```

The backend serves its [Scalar API reference](http://127.0.0.1:8000/scalar).

In another terminal:

```bash
cd ui
npm install
npm run dev
```

Open http://127.0.0.1:5173. Vite proxies `/api` to `127.0.0.1:8000`.
`VITE_API_BASE` overrides that URL. Harness uses configured DeepSeek or OpenRouter models.
Configure the workspace path in Settings. Model step and
run-time limits stay on the API.
Choose the model directly in the composer. Save or replace an OpenRouter or
DeepSeek key under **Settings → Providers**. The backend stores keys in the OS
keyring and still accepts keys from its `.env` for providers without a saved key.

## Features

- Responsive desktop sidebar and mobile drawer; light/dark themes.
- Real session history restored by saved IDs, with the last active chat restored.
  The API has no list-sessions endpoint, so discovery is limited to this browser.
- Streaming answers/thinking, expandable tool arguments/results, and copyable code.
- The API enforces model-step and run-time limits. The UI shows the stop notice
  when a run hits one.
- Composer context meter with the latest provider-reported input/output footprint. Hover/focus shows details and cumulative session
  usage separately; unmeasured/unloaded capacities stay unknown.
- Provider-reported input/output/total tokens below each completed turn, summed
  across its model calls. Partial and unavailable usage are labelled explicitly.
- Workspace and model changes start a new chat. The sidebar **+** opens the
  macOS folder picker in the desktop window.
- Delete a chat using its sidebar trash action and confirmation dialog. Active
  runs block deletion; deleting the last chat opens a fresh one.
- Search chats with Cmd/Ctrl+K; new chat with Cmd/Ctrl+Shift+O.
- Enter sends; Shift+Enter adds a line; IME composition does not submit.

The disconnect button stops reading the stream. It does **not** cancel server
execution; the existing API has no cancel endpoint. A deadline may also leave an
operation finishing in the background. The UI does not claim otherwise.

## Composer file picker

Type `@` in a chat with a workspace, then type a file or folder name. Use
the arrow keys and Enter, or click a match, to insert its workspace-relative
path into the draft. Escape closes the picker.

- [Composer](src/components/Composer.tsx) waits 120 ms after the last edit and
  cancels pending searches when the query changes. Bare `@` shows a typing hint.
- The picker calls
  `GET /sessions/{session_id}/files/search?query=runtime&limit=10&include_directories=true`.
  The [search route](../src/harness/api/routes/files.py) resolves the session's
  worktree and returns ranked relative paths. A trailing slash marks a folder.
- The [backend](../src/harness/workspaces/path_search.py) lazily opens a native
  FFF index for each worktree. FFF watches for file changes. The backend rechecks
  that each returned path exists within the worktree.
- The selected path is inserted as an inline `@path` in the message text.
  Paths with spaces are quoted, such as `@"docs/my notes.md"`.

[File icons](src/components/WorkspacePathIcon.tsx) use the path's filename or
extension. The picker, Files panel, and editor share the same icon mappings,
with a generic icon for unknown file types.
Expanding the Files panel opens the first file in the current folder listing
when there is no active preview.

## Validation

```bash
npm run build
npm run lint
```

Browser smoke checks:

1. Configure a cloud provider and select its model in the composer. Ask it to
   list the workspace files and expand the tool activity to inspect real arguments
   and results. The response should finish and return to Ready.
2. Change the model or workspace: a new chat should open. Reload to restore
   persisted messages.
3. In the desktop window, use the sidebar **+** to pick a folder and confirm a
   new chat opens on that path.
4. Check dark mode, chat search, sidebar collapse, and a narrow mobile viewport.

## Mac app

The same UI opens in a native window through Tauri. The Python API stays separate.

```bash
cd ui
npm install
npm run desktop
```

In another terminal, from the repository root, start the harness API with `uv run harness`.
The selected cloud provider must be configured. Settings shows **Choose**, which opens the macOS folder picker
and fills the workspace path. The browser at http://127.0.0.1:5173 still works; that
page has no system folder picker.

`npm run desktop:build` produces a `.app` under `src-tauri/target/release/bundle`.
The window loads the built frontend and does not start the Python API for you.


## Slash commands

Type `/context` in the composer and press Enter (or Send) to open the current
session's context dialog. The UI calls `GET /sessions/{session_id}/context`;
the command is not sent to the model or appended to conversation history.
The dialog shows the total context window, cumulative input and output tokens,
the model, and the latest compaction suggestion. Refresh fetches saved data
without running inference. Unmeasured capacity and suggestions display as
Unmeasured, and failed requests show Retry. Close with Escape or the close controls.
Context meters no longer appear below responses or the composer.

Type `/clear` and press Enter to clear the current session's messages and its
`transcript.jsonl` contents while retaining the session and workspace. The UI
asks for confirmation and calls `POST /sessions/{session_id}/clear`; a session
with a run in progress cannot be cleared.

Typing `/` opens the available-command picker. Continue typing to filter; use
↑/↓ and Enter or click a command to run it. Tab completes its name without
running it, and Escape dismisses the picker. The shared catalog lives in
`src/lib/commands.ts`; only implemented commands are listed.
