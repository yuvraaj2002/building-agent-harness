# Vire

![Vire banner](./assets/banner.png)

Open, model-agnostic coding agent harness — the local runtime that turns a language model into an agent that can take actions, manage context, recover from errors, and verify its work.

This is a research and engineering project: study each subsystem, implement it, measure the effect of each design choice, and keep the underlying LLM interchangeable.

## Status

Early stage. The product requirements and engineering roadmap live in [`AGENT_HARNESS_ENGINEERING_PRD.md`](./docs/AGENT_HARNESS_ENGINEERING_PRD.md).

### Completed: workspace-level APIs

- [x] `POST /workspaces` — validate and register a project folder, return its workspace ID, and initialize settings.
- [x] `GET /workspaces/{workspace_id}/settings` — retrieve saved workspace settings.
- [x] `PUT /workspaces/{workspace_id}/settings` — replace run limits, disabled tools, and tool-approval settings.
- [x] `GET /workspaces/{workspace_id}/sessions?limit=20&cursor=...` — list lightweight session summaries, newest first, with stable cursor pagination.
- [x] `DELETE /workspaces/{workspace_id}` — remove all Vire-owned workspace data, including settings and sessions, without touching project files; block deletion during active runs.

See [Workspace setup](#workspace-setup) for behavior and the [Scalar API reference](http://127.0.0.1:8000/scalar) to test the endpoints.

### Session-level settings

New sessions start with an empty `settings.json` (`{}`) in their session folder.
`GET /sessions/{session_id}/settings` returns `{"overrides": {...}, "effective": {...}}`:
`overrides` is the session's saved partial settings document, while `effective`
includes inherited workspace defaults and shows what the next run would use.
`PUT /sessions/{session_id}/settings` accepts and returns only the override
document (not the GET response wrapper). It fully replaces that document, and
`{}` clears all overrides, including model selection. Provider and model must
be supplied together. With neither saved, an execution must provide a run-only
selection or fail with 422; there is no implicit workspace model. Per-message
provider/model fields affect one run and never persist. Provider credentials
remain application-level. Omitted agent/tool overrides inherit registered
workspace settings on the next run; agent keys merge individually, while lists
and the complete `tool_approval` policy replace as a unit. Session settings are
isolated from workspace settings. PUT requires local access and returns 409
during a run. GET `/sessions/{session_id}` returns conversation state and the
current selection; GET `/settings` returns saved overrides and effective
workspace defaults. Session titles appear as `New conversation` until the first
user message, then use its whitespace-collapsed text truncated at a word
boundary (80 characters max). Titles and summary timestamps are stored in
`meta.json`; old or missing titles list as `New conversation`.

## Goals

- Accept a software engineering task, explore a repository, propose or apply changes in a controlled workspace, run tests, and return a verifiable report
- Hold the model constant while improving task completion, reliability, and efficiency through harness design
- Prefer Python 3.11+ and standard libraries; no agent orchestration framework for the core runtime

## Ground rules

- Learn → reason from first principles → implement → test → experiment → document
- Use a configured DeepSeek or OpenRouter model; test provider contracts with isolated HTTP response fixtures.
- Every milestone leaves a runnable system, tests, a short concept note, and a reproducible demo
- The model proposes; the runtime validates and enforces policy

## Agent skills

Place project skills in `.agents/skills/<skill-name>/SKILL.md` in the original project folder. Type `$` at the start of a composer draft to select one. Skills are read from the original project on each request, including for existing sessions.

## Workspace setup

Selecting a local folder registers it with `POST /workspaces`. The API validates
folder access, reports Git availability, worktree status, and branch when available,
and returns the workspace ID. Non-Git folders are supported. First registration
creates `settings.json` in the app data directory without modifying the project.
Existing settings are preserved on re-registration.

Use **Settings → Agent & access** or `GET`/`PUT /workspaces/{id}/settings` to
manage tool permissions and the agent's step and time limits. New workspace
settings disable no tools and require approval for every available tool call.
Changes take effect on the next run. The former global `/settings` API is removed;
workspaces without saved run limits use the built-in defaults. Session creation
still takes `workspace_path` for now.

`DELETE /workspaces/{workspace_id}` permanently removes the entire
`<app-data>/workspaces/<workspace_id>/` namespace: settings, sessions (including
artifacts), metadata, and any other Vire-owned workspace data. It **never
removes the project folder or its files**, and works by ID even if the project
was moved or is missing. A registered workspace with no chats can also be deleted
(success returns `{"deleted_session_ids": []}`). Unknown or invalid IDs return
404. Active runs return 409 before any data is removed. Like settings writes,
workspace deletion requires local loopback access and an allowed browser origin;
linked app-data namespaces/ancestors are rejected. The old
`DELETE /workspaces?path=…` contract is removed. Deleting an individual session
still preserves workspace settings.

## Website

Run the introductory website in `landing/` (served at `http://127.0.0.1:5174/`):

```bash
cd landing && npm ci && npm run dev -- --host 127.0.0.1 --port 5174
```

## Docs

Install [ripgrep (`rg`)](https://github.com/BurntSushi/ripgrep#installation) for the
[`search_files` workspace tool](src/harness/tools/README.md) and its tests.

Run `uv run vire` (or the `uv run harness` alias) and open the [Scalar API reference](http://127.0.0.1:8000/scalar).
FastAPI generates the reference from the running backend's OpenAPI schema.

| Document | Status | Description |
|---|---|---|
| [AGENT_HARNESS_ENGINEERING_PRD.md](./docs/AGENT_HARNESS_ENGINEERING_PRD.md) | Active | Product requirements and first-principles engineering roadmap |
| [agent-tools-master-guide.md](./docs/agent-tools-master-guide.md) | Implemented (Days 1–13) | Tool registry, validation, approvals, limits, pagination & patching |
| [context-management-master-guide.md](./docs/context-management-master-guide.md) | Implemented (Days 1–8) | Authoritative transcripts, token budgets, masking & compaction |
| [agent-skills-master-guide.md](./docs/agent-skills-master-guide.md) | Implemented (Days 1–4, 6–9) | Skill discovery, progressive disclosure, caching, scoping & security |
| [agent-loop-and-steering.md](./docs/harness-guides/agent-loop-and-steering.md) | Partial | Execution loop, steering, plan mode, doom-loop guards & crash recovery |
| [sandboxed-shell-and-terminal.md](./docs/harness-guides/sandboxed-shell-and-terminal.md) | Partial | Sandboxed shell execution, OS isolation, PTY streaming & background jobs |
| [workspace-isolation-and-worktrees.md](./docs/harness-guides/workspace-isolation-and-worktrees.md) | Partial | Workspace boundaries, Git worktrees & turn-level `/rewind` checkpoints |
| [subagents-and-orchestration.md](./docs/harness-guides/subagents-and-orchestration.md) | Pending | Subagent spawning, context isolation, parallel workers & cancellation |
| [memory-rules-and-indexing.md](./docs/harness-guides/memory-rules-and-indexing.md) | Pending | Hierarchical `AGENTS.md` / `CLAUDE.md` rules, memory & repo indexing |
| [mcp-and-extensibility.md](./docs/harness-guides/mcp-and-extensibility.md) | Pending | MCP client, deferred tool loading (`tool_search`) & lifecycle hooks |
| [providers-streaming-and-caching.md](./docs/harness-guides/providers-streaming-and-caching.md) | Partial | Provider adapters, prompt-cache breakpoints, retries & thinking tokens |
| [evals-replay-and-observability.md](./docs/harness-guides/evals-replay-and-observability.md) | Partial | Golden task evals, trace replay & cost/cache-hit observability |

## License

All rights reserved for now. License TBD.
