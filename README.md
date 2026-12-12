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
- Use a tool-capable Ollama model; test provider contracts with isolated HTTP response fixtures before adding another provider
- Every milestone leaves a runnable system, tests, a short concept note, and a reproducible demo
- The model proposes; the runtime validates and enforces policy

## Agent skills

Set `HARNESS_SKILLS_DIR="$PWD/skills"` when starting the harness from this checkout to enable the example catalog. Type `$` at the start of a composer draft to pick a skill, then write your request and send. The harness loads the selected skill before the model answers. The model can also call `load_skill` during a turn.

## Docs

| Document | Description |
|---|---|
| [AGENT_HARNESS_ENGINEERING_PRD.md](./AGENT_HARNESS_ENGINEERING_PRD.md) | Product requirements and first-principles engineering roadmap |

## License

All rights reserved for now. License TBD.
