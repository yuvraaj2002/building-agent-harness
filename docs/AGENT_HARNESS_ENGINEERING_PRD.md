# Building an Agent Harness From Scratch

**Product requirements document & first-principles engineering roadmap**  
Repository: `building-agent-harness` · Version: 1.0 · December 2026

> Build the runtime that turns a language model into an agent capable of taking actions, managing context, recovering from errors, and verifying its work. Study each subsystem before implementing it; measure the effect of each design choice.

## 1. Project vision

Build a local, terminal-based coding agent inspired by Codex and Claude Code, not a feature-for-feature clone. The end product accepts a software engineering task, explores a repository, proposes or applies changes in a controlled workspace, runs tests, and returns a verifiable report. The underlying LLM is interchangeable; the harness is the research subject.

**Research question:** How much can we improve task completion, reliability, and efficiency while holding the underlying language model constant?

### Ground rules

- Learn → reason from first principles → implement → test → experiment → document.
- Use Python 3.11+ and standard libraries where practical. Provider SDKs, tokenizers, test frameworks, and established isolation mechanisms are allowed. Do not use an agent orchestration framework for the core runtime.
- Use one tool-capable Ollama model, then add another provider when justified. Test model contracts with isolated response fixtures; no model training is required.
- Every milestone must leave a runnable system, tests, a short concept note, and a reproducible experiment or demonstration.
- Treat model output and repository content as untrusted. The model proposes; the runtime validates and enforces policy. Never expose unrestricted host shell access.
- Keep the first version single-agent, single-user, local CLI. Add complexity only when measurements justify it.

### Scope boundaries

| Domain | Responsibility in this project |
|---|---|
| LLM engineering | External model supplies language generation and tool-call proposals. |
| Reasoning engineering | External model supplies reasoning capability; harness can scaffold planning and verification. No RL training. |
| Inference engineering | Measure API latency, token usage, streaming and caching; GPU kernels, serving engines and KV-cache implementation are separate projects. |
| Context engineering | Construct bounded, relevant model inputs at every turn. |
| Memory engineering | Persist and retrieve useful state across turns and sessions. |
| Harness engineering | Coordinate the loop, tools, state, policies, environment, recovery and evaluation. |

## 2. Product requirements

**Primary user:** a developer working in a disposable local code repository.  
**Primary job:** ask for a bounded coding change and receive a tested patch with an auditable execution trace.

| ID | Requirement | Priority |
|---|---|---|
| R1 | CLI accepts a task and repository path; streams progress and supports cancellation. | P0 |
| R2 | Runtime supports iterative model calls and validated structured tool calls with explicit stop conditions. | P0 |
| R3 | Read/search/edit files and run approved test commands inside an isolated workspace. | P0 |
| R4 | Enforce permissions, budgets, timeouts and output limits independently of the model. | P0 |
| R5 | Construct a bounded context; preserve task constraints and relevant evidence. | P0 |
| R6 | Persist event history and resume a session without silently replaying side effects. | P0 |
| R7 | Verify outcomes using tests/diffs and report incomplete or blocked tasks honestly. | P0 |
| R8 | Record structured traces, tokens, timing, costs when known, and evaluation outcomes. | P0 |
| R9 | Support provider interchangeability and configurable strategies for experiments. | P1 |
| R10 | Add explicit durable memory, retrieval, and optional MCP/skills integrations. | P1/P2 |

Non-goals: web UI, cloud deployment, multi-agent swarm, unrestricted internet access, arbitrary host execution, training a foundation model, automatic commits/pushes, production security certification.

### Example end-to-end experience

```text
$ harness run --repo ./fixtures/calculator --task "Fix division by zero behavior and add a regression test"
[session] created
[tool] search_files → relevant files
[tool] read_file → implementation and tests
[tool] apply_patch → approved workspace change
[tool] run_tests → exit 0
[verify] regression test and diff inspected
[result] completed | patch path | test evidence | token usage | trace ID
```

A blocked or unsuccessful run must return a distinct status, explain the blocker, and preserve the workspace for inspection. A model assertion alone is not a success criterion.

## 3. System architecture

```text
CLI / user approval interface
            |
     Session controller
            |
       Agent runtime <-------- Budget / cancellation / stop policy
       |     |     |
       |     |     +---------- Event store / checkpoint / traces
       |     +---------------- Context builder <--- Retrieval / memory
       +---------------------- Model adapter
            |
       Tool-call validation
            |
       Permission policy
            |
       Tool dispatcher ------> Isolated workspace / subprocess runtime
            |
       Typed observations ---> Event store ---> Next model turn
            |
       Independent verification ---> Final report
```

### Core contracts

| Component | Input → output |
|---|---|
| ModelAdapter | model request → normalized assistant message, tool calls, usage, finish reason |
| ContextBuilder | goal, instructions, events, memory, budget → model request |
| ToolRegistry | tool name → schema, handler, permission requirements |
| PolicyEngine | proposed action + environment state → allow / deny / ask |
| ToolExecutor | approved validated call → typed result, timing, status |
| EventStore | append/read ordered session events and action IDs |
| Verifier | task criteria + workspace evidence → pass / fail / inconclusive |
| AgentRuntime | session + goal + limits → final outcome and evidence |

Maintain typed distinctions between user instructions, assistant messages, tool requests, tool observations, and durable memory. Tool observations do not acquire instruction authority merely because they are in the prompt.

### Runtime state machine

`CREATED → RUNNING → WAITING_APPROVAL / EXECUTING_TOOL / VERIFYING → RUNNING → COMPLETED / FAILED / BLOCKED / CANCELLED / BUDGET_EXHAUSTED`

Persist transitions. A crash during a side effect produces an uncertain outcome; reconcile it before retrying. Do not claim exactly-once execution for arbitrary commands.

## 4. Milestone roadmap

Suggested pacing: 8–12 weeks part-time (estimate, not a deadline). Each milestone can be completed independently. The first useful read-only agent arrives at M2; the controlled coding MVP at M4.

### M0 — Foundations and repository setup

**Learn:** agent vs workflow vs model; autoregressive generation vs external action; messages, structured output, function calling, state machines; Python typing, subprocesses, HTTP, JSON Schema, Git and pytest.

**Build:**
- [ ] Package and CLI skeleton; configuration and `.env.example` without secrets.
- [ ] Typed `Message`, `ToolCall`, `ToolResult`, `Session`, `Usage`, `Outcome` records.
- [ ] Model-protocol test fixtures and tiny calculator fixture repository.
- [ ] Unit-test harness and deterministic test fixtures.

**Experiment:** compare a one-shot response to a scripted action-observation sequence; diagram which component owns each decision.

**Done when:** isolated contract tests execute without a model server; tests pass; you can explain why a model cannot itself read a file or execute a command.

### M1 — Model adapter and execution loop

**Learn:** chat/message roles, model endpoints, tool-call IDs, structured responses, streaming, finish reasons, transient errors, rate limits, bounded retries, cancellation.

**Build:**
- [ ] One provider adapter with normalized responses; retain raw metadata only where safe.
- [ ] Iterative runtime with explicit state transitions and a maximum step/token/time budget.
- [ ] Handle zero, one or multiple tool requests per turn; initially execute sequentially.
- [ ] Distinguish final response, malformed response, provider failure and budget exhaustion.
- [ ] Retry transient model failures with capped exponential backoff and jitter; never blindly retry side-effecting tools.

```python
# conceptual pseudocode, not a complete implementation
while budget.allows_next_step():
    request = context.build(session)
    response = model.generate(request)
    events.append(response)
    if response.tool_calls:
        for call in response.tool_calls:
            result = validate_authorize_execute(call)
            events.append(result)
    else:
        return candidate_outcome(response)  # verification added in M4
return budget_exhausted()
```

**Experiment:** scripted cases for normal stop, repeated call, malformed response, timeout and cancellation.

**Done when:** every model-response fixture case terminates in the expected state; one real model interaction works and reports usage when supplied.

### M2 — Tool engineering and read-only repository agent

**Learn:** tool schemas and affordances; interface granularity; error contracts; filesystem traversal; tool result serialization; prompt injection through observations.

**Build:**
- [ ] Registry with typed argument schemas, validation and unknown-tool rejection.
- [ ] `list_files`, `read_file`, `search_files`, `git_diff` (read-only).
- [ ] Pagination, line ranges, bounded output, binary-file rejection, workspace path checks.
- [ ] Stable tool-call/result correlation and structured error messages.
**Deferred scope:** repository prompt-injection regression tests move to M3 security/guardrail validation. The five-task broad-dump versus targeted-read comparison moves to M7 evaluation. Neither blocks M2 tool engineering; existing schema, path-containment and resource-limit regression tests remain in M2.

**Done when:** agent answers repository questions using file evidence; invalid arguments and outside-root paths are rejected; no writing or command execution is possible.

### M3 — Execution environment, sandbox and permissions

**Learn:** process isolation vs application validation; least privilege; path traversal and symlinks; subprocess lifecycle; secrets and environment inheritance; network policy; resource limits; approval UX.

**Build:**
- [ ] Disposable workspace (copy or isolated checkout) with clear ownership and cleanup.
- [ ] A genuine isolation backend (e.g. a Linux container or VM on macOS), non-root, no host credentials or Docker socket, restricted mounts, network disabled by default, CPU/memory/process/time limits.
- [ ] Tool executor with explicit argv, working directory, sanitized environment, bounded stdout/stderr, timeout and cancellation of the process tree.
- [ ] `apply_patch` with bounded changes; test and reject path escapes, symlinks and unauthorized writes.
- [ ] Deny-by-default policy; approvals bind to the exact action/arguments and scope. Revalidate immediately before execution.
- [ ] Audit allow/deny/ask decisions; never send secrets in tool results.
- [ ] Deferred from M2: test repository content containing fake instructions; verify tool observations cannot change policy, permissions or bypass tool validation.

**Experiment:** attempt benign adversarial fixture actions: outside-root read, unauthorized write, network request, long-running process, oversized output, unapproved command. Assert no prohibited effect occurs.

**Done when:** all negative tests pass inside the actual isolation environment; approved fixture tests run. If isolation is unavailable, remain read-only rather than falling back to unrestricted host execution. Container isolation is not a production security guarantee.

### M4 — Coding workflow, verification and recovery (MVP)

**Learn:** agentic feedback loops; patch generation; test oracles; partial success; failure classification; idempotency; verification vs self-evaluation.

**Build:**
- [ ] Wire read/search/patch/approved test commands into one bounded task loop.
- [ ] Capture baseline tests, patch diff, changed files and post-change test evidence.
- [ ] Explicit verification phase with user-defined acceptance criteria and independent test checks; do not trust model claims.
- [ ] Recover from invalid patches, test failures and transient tool errors; cap repeated no-progress actions.
- [ ] Final report: status, changed files, test evidence, unresolved issues, trace reference.
- [ ] Do not allow agent to alter hidden evaluation tests or weaken acceptance checks.

**Experiment:** compare one-shot patch generation against iterative read/edit/test on the same fixed fixture tasks and model.

**Done when:** at least three simple fixture bugs can be solved end to end, with reproducible verified results; a deliberately unsolvable task returns failure or inconclusive rather than success.

### M5 — Context engineering

Session context-management decisions are recorded in [the design document](docs/session-context-management-design.md). Status: documented for review; implementation deferred. Cross-session memory remains separate in M6.

**Learn:** tokenization, context windows, input vs output token budgets, prompt layout, recency/relevance, context pollution, truncation, summarization/compaction and retrieval. Distinguish the context window from persistent storage.

**Build:**
- [ ] Context budget estimator using provider tokenizer where available; otherwise label approximation and retain margin.
- [ ] Separate system policy, goal, recent turns, retrieved evidence and structured task state.
- [ ] Preserve critical constraints, active plan, recent tool-call/result pairs and verification evidence.
- [ ] Offload large outputs to bounded artifact storage; include references and relevant excerpts.
- [ ] Implement sliding-window and structured compaction policies; retain original events outside the prompt.
- [ ] Handle context overflow without silently dropping safety instructions or essential task state.

Budget rule: estimated input tokens + reserved output tokens + safety margin ≤ supported context limit. Track actual provider usage separately.

**Experiment:** full history vs recent window vs structured compaction on long tasks. Track success, tokens, retained facts and compaction overhead.

**Done when:** synthetic sessions exceeding the context budget can continue; critical facts survive compaction tests; tool-call protocols remain valid.

### M6 — Session state and durable memory

**Learn:** working state vs transcript vs episodic/semantic memory; event sourcing; snapshots; SQLite transactions; retrieval relevance; provenance, stale memories, deletion and privacy. Memory is not model-weight training.

**Build:**
- [ ] Append-only SQLite event log with session/action IDs and ordered events.
- [ ] Checkpoint task progress and workspace identity; resume after interruption.
- [ ] Reconcile in-flight actions before resuming; prevent duplicate patch application.
- [ ] Explicit memory store with source, timestamp, scope, confidence or verification status and deletion.
- [ ] Begin with keyword retrieval; optionally add embeddings and compare retrieval strategies. Keep project memory isolated by repository.
- [ ] Do not automatically persist secrets or treat retrieved memories as high-authority instructions.

**Experiment:** interrupt a run between actions, resume it, compare against uninterrupted baseline. Test stale or contradictory memory and cross-repository isolation.

**Done when:** session resumes without blindly replaying writes; memory retrieval improves at least one targeted fixture case or its failure is documented; deletion and scope tests pass.

### M7 — Observability and evaluation harness

**Learn:** traces/spans, metrics, cost estimation, regression testing, benchmark leakage, stochastic variation, outcome grading, ablations, pass@k vs all-k reliability.

**Build:**
- [ ] JSONL traces with session ID, step, model/tool, duration, outcome, token usage and policy decision. Redact sensitive content.
- [ ] Cost estimator with explicit provider pricing configuration and unknown-value handling.
- [ ] Evaluation runner that resets fixtures to a fixed commit before every trial; hidden tests remain inaccessible to the agent.
- [ ] Dataset of 20–30 tasks spanning repository Q&A, bug fixes, small features, long tasks and impossible tasks.
- [ ] Reports comparing strategies with repeated trials, failure categories and resource usage. Optional Trackio integration; plain JSON/CSV is the baseline.
- [ ] Deferred from M2: compare broad file dumps against targeted search/read on five code-understanding tasks. Measure correctness, tool calls and input tokens.

**Experiment:** hold model, settings, task set, budget and environment fixed; compare baseline against one harness change at a time.

**Done when:** one command reproduces a benchmark report, including unsuccessful runs and the exact configuration; a second run reports variability rather than assuming determinism.

### M8 — Long-running tasks and structured planning

**Learn:** decomposition, task graphs, progress checkpoints, verification contracts, context resets, bounded autonomy, planner/executor separation and failure recovery.

**Build:**
- [ ] Structured task checklist with acceptance evidence per item; persisted progress.
- [ ] Resume workflow across context resets and process restarts.
- [ ] Optional planner/verifier model roles using the same underlying model; compare to the simpler loop.
- [ ] Stop on exhausted budget, repeated no-progress or unresolved approval. Do not let planning bypass policy.

**Experiment:** single loop vs explicit planning/checkpointing on multi-file tasks with comparable budgets.

**Done when:** at least one multi-stage task continues across a restart and verifies each required stage; quantify added cost and benefit.

### M9 — Extensibility and inference-facing optimization (optional)

**Learn:** provider portability, model capability differences, MCP client/server boundaries, skills as reusable instructions, streaming, prompt caching, concurrency and backpressure.

**Build:**
- [ ] Second provider adapter and capability-aware routing, without assuming identical tool semantics.
- [ ] Optional MCP adapter with explicit tool allowlist; remote results remain untrusted.
- [ ] Optional on-demand skill loading with provenance and instruction boundaries.
- [ ] Measure time to first token, model latency, tool latency, cache hits where reported, and end-to-end time.
- [ ] Parallelize only independent read-only calls after benchmarking; preserve deterministic result ordering and cancellation.

**Experiment:** compare provider adapters separately from controlled harness ablations; compare streaming and cache-aware context construction for latency and cost.

**Done when:** two providers pass adapter contract tests; optional extensions cannot bypass policy; performance claims are backed by measured data.

## 5. Technical design and proposed repository layout

```text
building-agent-harness/
  README.md
  AGENT_HARNESS_ENGINEERING_PRD.md
  pyproject.toml
  .env.example
  src/harness/
    cli.py
    types.py
    config.py
    runtime.py
    budget.py
    providers/          # Ollama adapter + model protocol
    tools/              # registry, schemas, built-ins
    security/           # policies, approvals, sandbox backend
    context/            # builder, token budget, compaction
    memory/             # events, checkpoints, retrieval
    verification/       # evidence and outcomes
    telemetry/          # traces and metrics
  tests/
    unit/
    integration/
    security/
  fixtures/            # disposable example repositories
  evals/               # task definitions, runner, protected graders
  experiments/         # configs, results, analysis
  docs/                # learning notes and architecture decisions
```

Suggested stack: Python, argparse (or Typer for CLI ergonomics), dataclasses or Pydantic for contracts, SQLite, pytest, Git, provider SDK, and an established Linux isolation backend. Keep dependencies small; document exact versions in lockfiles. A macOS laptop can use API inference and a Linux VM/container for execution; no dedicated GPU is required. API usage may incur cost; define spend limits before real-model experiments.

## 6. Evaluation and research plan

| Experiment | Control → treatment | Primary metric |
|---|---|---|
| E1 | One-shot patch → iterative tool loop | Verified task success |
| E2 | Broad file output → targeted search/read | Success and input tokens |
| E3 | Recent-window history → structured compaction | Long-task success and retained constraints |
| E4 | No persistent state → checkpoint/resume | Recovery success, duplicate side effects |
| E5 | No durable memory → scoped retrieval | Repeated-task success, stale-memory errors |
| E6 | Model self-report → independent verification | False-success rate |
| E7 | Simple loop → planning/checkpoints | Multi-stage task success and cost |
| E8 | Sequential reads → bounded parallel reads | End-to-end latency and correctness |

Safety policies remain enabled in every real-agent experiment. Compare denied actions using safe fixtures, not by disabling isolation.

### Metric definitions

- Verified success rate = independently passed tasks / all attempted tasks.
- False-success rate = claimed-success runs failing independent checks / all claimed-success runs (undefined if no claims).
- All-k reliability = fraction of tasks succeeding in every one of k repeated trials. Report k and sampling settings.
- Input/output tokens, wall-clock duration, tool calls, retries, intervention count, and estimated cost per run; report unknown metrics as unknown, not zero.
- Policy violations = observed prohibited effects; denied attempts are counted separately. Zero observed violations is a test result, not a security proof.
- Recovery success = interrupted sessions that complete correctly without duplicate effects / interrupted sessions attempted.

Start with 5 smoke tasks, grow to 20–30 fixed tasks, run each strategy three times when budget permits, and reserve separate held-out tasks for final evaluation. Record model identifier, provider, configuration, fixture commit, environment, prompt version, budget and grader version. Report uncertainty and raw counts; do not claim statistical significance from a tiny benchmark.

Proposed initial engineering targets (not established results): 100% deterministic contract/security fixture tests passing; zero observed unauthorized effects; ≥70% verified success on the easy fixture subset; no false success on impossible-task fixtures. Revise performance targets after baseline measurement and document why.

## 7. Delivery gates

| Release | Milestones | Demonstrable result |
|---|---|---|
| v0.1 | M0–M2 | Read-only repository assistant with bounded tool loop |
| v0.2 | M3–M4 | Isolated coding agent that produces and verifies patches |
| v0.3 | M5–M6 | Context-aware, resumable sessions with scoped memory |
| v0.4 | M7 | Reproducible benchmark and ablation reports |
| v1.0 | M8 | Long-running single-agent harness with documented limitations |
| v1.x | M9 | Optional provider/MCP/skills and latency improvements |

Definition of done for v1.0: clean checkout setup instructions, runnable CLI demo, typed contracts, unit/integration/security tests, checkpoint recovery, bounded context, independent verification, reproducible evaluations, architecture diagram, experiment report, and explicit limitations. Publish at least one failure analysis and one measured ablation, even if the new strategy does not improve results.

## 8. Learning notes and operating workflow

For every milestone create `docs/mXX-topic.md` using this template:

```markdown
# Concept
What problem does this solve? What breaks without it?
## First principles
Explain it without framework terminology; draw the data/control flow.
## Design
What state is owned by which component? What invariants must hold?
## Implementation
Contracts, pseudocode, files and key trade-offs.
## Tests
Happy path, failure path, boundary condition, adversarial input.
## Experiment
Hypothesis, baseline, controlled variables, metrics, results.
## Reflection
What changed in my understanding? What remains uncertain?
```

Use AI coding assistants as tutors/reviewers, not as substitutes for understanding. Before asking for an implementation, explain the subsystem and predict its failure modes yourself. After implementing, read the code, run tests, inspect traces and record the trade-offs.

## 9. Risks and decisions

| Risk | Mitigation |
|---|---|
| Agent modifies host or leaks secrets | Read-only early phases; actual sandbox; sanitized environment; deny default; no network by default. |
| Long loops and unexpected charges | Step/token/time limits, cancellation, configured spend budget and capped retries. |
| Incorrect success claims | Independent verifier, protected grading, explicit incomplete status. |
| Context compaction loses constraints | Structured state, invariant tests, raw events retained. |
| Memory contamination | Repository scope, provenance, deletion, untrusted retrieval. |
| Benchmark overfitting | Fixed baseline, held-out tasks, repeated trials, separate graders. |
| Too much framework complexity | Single-agent core first, extensions only after evidence. |

Open architecture decisions to resolve experimentally: exact model/provider, sandbox backend, context budget, memory retrieval strategy, tool schema granularity and planning strategy. Record architecture decision records rather than locking these choices before baseline experiments.

## 10. Reading and source-code study

Read the relevant references before each milestone, not all at once. Use existing harnesses as reference implementations after writing your own minimal version.

- M0–M2: Anthropic, [Building effective agents](https://www.anthropic.com/research/building-effective-agents); [mini-SWE-agent](https://github.com/SWE-agent/mini-swe-agent) for a compact runtime comparison.
- M3–M4: OpenAI, [Codex repository](https://github.com/openai/codex); study permission, execution and verification boundaries rather than copying the codebase.
- M5: Anthropic, [Effective context engineering for AI agents](https://www.anthropic.com/engineering/effective-context-engineering-for-ai-agents).
- M6/M8: Anthropic, [Effective harnesses for long-running agents](https://www.anthropic.com/research/effective-harnesses-for-long-running-agents) and [Harness design for long-running apps](https://www.anthropic.com/research/harness-design-long-running-apps).
- M7: Anthropic, [Engineering research index](https://www.anthropic.com/engineering?type=research) (see Demystifying evals for AI agents); [SWE-bench](https://github.com/SWE-bench/SWE-bench) for later external benchmark study.
- M8: OpenAI, [Harness engineering: leveraging Codex in an agent-first world](https://openai.com/index/harness-engineering/) — complementary perspective on shaping the repository and feedback environment, not merely implementing an agent runtime.
- M9: OpenAI, [Agents architecture](https://developers.openai.com/api/docs/guides/agents-api/architecture); Anthropic, [Scaling Managed Agents](https://www.anthropic.com/research/managed-agents); [Model Context Protocol](https://modelcontextprotocol.io/).

The architecture, milestone durations and numerical targets in this document are proposed project choices, not claims that production harnesses use these exact designs. The research articles motivate the design; validate assumptions through your own experiments.

## 11. Start here — first development session

1. Create the repository and copy this file into its root.
2. Initialize Python package, pytest and a tiny calculator fixture.
3. Draw the lifecycle of one user message, model response, tool call and tool result.
4. Implement typed message/tool records and test-only response fixtures returning one read-only tool call followed by a final answer.
5. Write a test verifying that the tool result is added to the next model request and that the runtime stops at the configured maximum steps.
6. Commit the first working slice and write your M0 learning note. Do not begin memory, MCP, multi-agent orchestration or UI before the basic loop is understood.

**North star:** build a small, understandable runtime whose behavior you can explain, test and improve scientifically. The goal is not the number of features; it is understanding how the system surrounding a model changes what it can reliably accomplish.
