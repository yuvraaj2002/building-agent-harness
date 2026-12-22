# Workspace tool settings — implementation plan

**Status:** Backend and FastAPI endpoints implemented. The workspace settings UI is deferred.

## Goal and behavior

A user can disable an agent tool for a workspace. The setting applies to every chat in that workspace, survives a restart, and takes effect when the next run builds its runtime. Other workspaces are unaffected. An active run keeps the settings it started with, including when it receives a steering message. This is not an emergency stop or a general sandbox: it removes the named tool from the agent registry, not the underlying capability from every possible interface.

Keep the current per-run runtime lifecycle. The settings file is the source of truth; a run's registry is a snapshot. No live `unregister()` method or session-level override is needed for v1.

## 1. Storage and schema

- Add a `WorkspaceSettings` model and `WorkspaceSettingsStore` under `src/harness/settings/`, separate from the existing user-level settings. Store data in `<app-data>/workspaces/<workspace-id>/settings.json`, next to `workspace.json`, never in the repository. Use the same app-data root and canonical workspace identity as `TranscriptStore`; share path resolution rather than introducing a second key algorithm. Workspace identity is path-based: aliases that resolve to the same directory share settings; moving the workspace does not automatically migrate settings.
- Initial file format: `{"disabled_tools": ["apply_patch"]}`. Use exact registry names and normalize duplicates/order. Missing file means no additional restrictions; do not create a file on read. No migration is needed. Keep unrelated settings out of the first version.
- Validate reads and writes. Reject malformed data and surface a clear configuration error if the file cannot be read; do not silently enable tools. Save by atomic replacement, using the existing user settings store as a reference. Reject unsafe storage paths, including symlinks where they could redirect reads or writes outside app-owned storage.
- Keep settings when a single chat or all workspace chats are deleted. `TranscriptStore.delete_workspace()` currently removes the entire app-data workspace directory, even though the API describes the operation as deleting chat history. Change it to remove transcript-owned data only. Preserve the current cleanup for workspaces without settings where possible, and never recursively remove the shared directory; a concurrent settings write must not be deleted.

## 2. Runtime and enforcement

- Load workspace settings from the session's trusted workspace path at run setup in `src/harness/api/services/session_execution.py`, using the same data root as the session repository. Pass the disabled names explicitly to `build_runtime_for_session()` in `src/harness/api/runtime_factory.py`; the runtime factory should not have to discover the app's storage root. Wire both streaming and explicit compaction, which currently build runtimes through this factory. Unbound sessions retain their existing behavior.
- In `src/harness/tools/registry.py`, skip disabled specs during workspace registry construction. Existing conditions still apply: settings can remove available tools but cannot turn on tools that workspace or Git checks excluded. Pass that same filtered registry to the adapter and runtime. A disabled tool is absent from the advertised specs and a call to it returns `unknown_tool` without running its handler.
- If settings cannot be loaded, fail setup with a clear server-side configuration error, before streaming or starting inference. Ensure run reservations are released on setup failure. Changing settings does not mutate an active registry.

## 3. API and UI

- Add `GET /workspaces/settings?path=…` and `PUT /workspaces/settings?path=…` in `src/harness/api/routes/workspaces.py`. Use existing workspace path validation and the local-origin/loopback guard from the user-settings write endpoint. `GET` returns saved values or defaults; `PUT` replaces the document and returns the saved values. An empty list resets the overrides. Full replacement is sufficient for this one-field version; concurrent successful edits are last-write-wins.
- Validate new disabled names against built-in tool names, not the subset available in that workspace today. This allows disabling a Git tool before a repo becomes a work tree. On load, tolerate well-formed names that no longer exist after an upgrade, so renamed or removed tools don't make the workspace unusable. Use a shared catalog rather than duplicating names in the API and registry.
- Deliver the backend and API first. As a follow-up, add a **Tools** section to workspace settings in the UI. Show the difference between a tool disabled by the user and one unavailable in this workspace. Populate the list from the backend catalog, not a hard-coded frontend list. Label saves **Applies to the next run** and surface save failures without showing unsaved values as active.

## 4. Verification and acceptance

- **Storage:** Missing file returns defaults without writing; settings round-trip, survive a fresh store/app, and are isolated across workspace IDs. Cover path aliases, invalid JSON, unreadable files, and unsafe paths.
- **Registry:** Disabled tools are omitted from model-facing specs and return `unknown_tool` without invoking their handlers. Existing Git/edit gates, unbound sessions, and unrelated tools behave as before.
- **API and runtime integration:** Disable `apply_patch`, verify it is absent in the next run for two chats in workspace A and still present in workspace B, then reset the setting and verify it returns. Make the provider request the disabled tool anyway and verify no file changes. Verify a mid-run save leaves that run unchanged and affects the next one. Cover invalid requests, nonlocal writes, setup failures, and explicit compaction.
- **Deletion:** Deleting workspace chat history does not delete `settings.json`, including when settings are written during cleanup. Reopening the same workspace still applies the policy. Preserve existing active-run deletion protection and ensure repository files are untouched.

## Review decisions

1. **Scope:** One tool policy per canonical workspace, shared by all chats; no per-chat overrides.
2. **Timing:** Next run, not immediate revocation.
3. **Deletion:** Delete history without resetting workspace settings. Reset via an empty disabled list.
4. **Delivery:** Backend and API in the first change; UI in a follow-up.
