# Building Agent Harness

![Building Agent Harness banner](./assets/banner.png)

Build a local, terminal-based coding agent harness from scratch — the runtime that turns a language model into an agent that can take actions, manage context, recover from errors, and verify its work.

This is a research and engineering project: study each subsystem, implement it, measure the effect of each design choice, and keep the underlying LLM interchangeable.

## Status

Early stage. The product requirements and engineering roadmap live in [`AGENT_HARNESS_ENGINEERING_PRD.md`](./AGENT_HARNESS_ENGINEERING_PRD.md).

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

## Docs

Install [ripgrep (`rg`)](https://github.com/BurntSushi/ripgrep#installation) for the
[`search_files` workspace tool](src/harness/tools/README.md) and its tests.

Run `uv run harness` and open the [Scalar API reference](http://127.0.0.1:8000/scalar).
FastAPI generates the reference from the running backend's OpenAPI schema.

| Document | Description |
|---|---|
| [AGENT_HARNESS_ENGINEERING_PRD.md](./AGENT_HARNESS_ENGINEERING_PRD.md) | Product requirements and first-principles engineering roadmap |

## License

All rights reserved for now. License TBD.
