# Session context management

Date: 2026-12-08  
Status: Partially implemented: local transcripts, request budgeting and compaction-needed events. Summary generation remains pending.

This document records the decisions for the first context-management module. It expands PRD milestone M5. Sandboxing work is paused. Subsequent user requests authorized incremental implementation; automatic summarization remains outside the completed work.

## Goal and scope

Keep a session usable as its conversation and tool evidence grow beyond the model's input budget. Preserve the original history locally while sending a bounded working context to the model.

The first version covers the current session, including restoring its working context after an app restart. Cross-session memory, project knowledge retrieval, embeddings, model fine-tuning, and sandboxing are outside this scope.

Two measurements must remain separate:

- **Cumulative usage:** input and output tokens reported across model calls, including summarization. Repeated history is counted on each call. This measures work spent, not context occupancy.
- **Context occupancy:** tokens in the fully formatted next request, with output space reserved. This determines whether compaction is needed. The previous call's usage cannot account for newly added messages or tool results.

## Agreed decisions

### Local history and working context

Preserve the full transcript in Harness-managed local application data alongside session storage, outside the source repository and session worktree. Do not write transcripts into the selected project by default. This avoids accidental commits and routine exposure through repository tools.

Compaction replaces older material only in the model's working context. It must not delete or overwrite the original transcript. An explicit transcript export can be added later.

Persist the active summary and the transcript position or message IDs it covers. After restart, reconstruct the working context from that summary and the uncovered exchanges. Keep references to original messages so summarized evidence can be traced back to its source.

### Model and budget

Initial model: `LiquidAI/lfm2.5-1.2b-instruct:latest`.

| Budget component | Initial tokens |
| --- | ---: |
| Configured context window | 32,768 |
| Reserved output | 4,096 |
| Safety margin | 2,048 |
| Maximum input under this rule | 26,624 |

The rule is:

`next_request_input + reserved_output + safety_margin <= effective_context_window`

Explicitly configure the Ollama context window and generation limit; do not rely on implicit defaults. Verify the effective allocation. If the effective window is smaller, reduce the usable budget accordingly rather than assuming 32,768 is available.

These are starting settings, not benchmarked optimal values. Compaction itself also needs a bounded prompt and output budget.

Research on 2026-12-08 found a metadata discrepancy: the installed GGUF reported `lfm2.context_length = 128000`, while Liquid's model card documents 32,768 tokens. Use 32,768 as the conservative supported ceiling pending further verification. The model was unloaded during inspection, so no active allocation was confirmed.

Sources: [Liquid model card](https://huggingface.co/LiquidAI/LFM2.5-1.2B-Instruct), [Ollama listing](https://ollama.com/LiquidAI/lfm2.5-1.2b-instruct). Metadata and remote listings may change.

### Incremental implementation: threshold detection

The user subsequently chose tokenizer-based preflight checks and pausing before
oversized calls. Request a 32,768-token context and cap generation at 4,096 tokens.
Verify active allocation; count Ollama's rendered request with the pinned Liquid
tokenizer before every invocation, including calls within a tool loop.

Emit `context_updated` snapshots separately from cumulative usage. Emit
`compaction_required` and pause at 85% occupancy (27,853 tokens at 32,768), or
sooner if the input would violate the output reserve and safety margin. The
26,624-token input budget remains in force; the 85% threshold does not override
it. This stage preserves history and emits the need for compaction without
claiming that a summary has been generated. See [API documentation](API_Documentation.md)
for current contracts, model compatibility limits and validation evidence.

### Tokenization

Use the model tokenizer. The user chose this over a character-based or other approximate fallback.

Before implementing automatic budgeting, verify compatibility with the installed Ollama model's tokenizer and chat template. Counts must cover the rendered request, including role delimiters, tool definitions, serialized arguments, and tool results—not just plain message content.

Compare local counts against Ollama's reported prompt usage to detect discrepancies. Do not label counts exact unless compatibility is established. If a matching tokenizer/template cannot be established, surface that limitation; silently substituting an approximate estimator is not an agreed fallback.

### Summary generation

Use the same local Liquid model initially. Keep the summarizer replaceable so a separately fine-tuned model can be introduced later without redesigning session storage.

Generate a structured summary containing:

- Current goal and user constraints.
- Decisions and their reasons.
- Completed work and verification evidence.
- Relevant files, symbols, and source-message references.
- Unresolved issues, uncertainties, and failed attempts worth retaining.
- Next steps and active task state.

Keep system instructions separately. A generated summary is fallible session data, not policy, and cannot grant permissions. Retain recent complete conversation exchanges and tool-call/result groups verbatim.

For repeated compaction, combine the previous summary with newly aged exchanges. Use bounded chunks when the summarization input would otherwise be too large. Preserve source references through successive summaries.

### Automatic and manual triggers

Check the full next-request budget before every model invocation, including calls made during an agent run. Trigger compaction before the request would cross its usable input budget. Do not wait for an Ollama overflow error.

Expose `/summarize` as a client command that compacts the context used by future requests, rather than merely asking the assistant to print a summary. Run it immediately when idle; during an active run, queue it until a safe boundary.

Never cut between an assistant's tool request and its corresponding results. Preserve the protocol integrity of complete groups, including assistant turns proposing multiple tools.

### Atomic replacement and failure handling

Keep the previous context active until the candidate summary has been generated, structurally validated, and checked against the reconstructed context budget. Persist the summary and its coverage together before switching the active context.

If summarization fails or cannot free enough space, retain the original history and previous summary, emit a visible failure event, and pause the run with an actionable error. Do not silently discard history, send an oversized request, or retry indefinitely.

Successful compaction can still lose meaning even when it fits the budget. Retained-fact tests are required; token reduction alone is insufficient evidence of correctness.

### SSE and UI

Stream compaction started, completed, and failed states through the existing SSE flow. The UI should explain when the agent is compacting and whether work can continue.

Show context occupancy separately from cumulative token usage. Label preflight counts appropriately until tokenizer/template compatibility is verified. Include summarization usage in cumulative accounting without confusing it with the primary task's context occupancy.

Exact event names, payloads, endpoint contracts, and UI layout remain implementation design details; no new API contract is established by this document.

## Proposed module responsibilities

| Responsibility | Purpose |
| --- | --- |
| Context policy and budget | Resolve effective limits, reserves, and compaction eligibility |
| Token counting | Count the rendered provider request using the matching tokenizer/template |
| Context assembly | Combine instructions, summary, and uncovered complete exchanges |
| Compaction service | Select older complete groups, generate and validate bounded summaries |
| Session persistence | Preserve history, summary versions, coverage, and active state |
| Runtime and SSE integration | Check before calls, queue manual requests, publish status and usage |
| Chat integration | Handle `/summarize` and display compaction and occupancy |

These are responsibilities, not a commitment to particular filenames or classes. Reuse existing session storage and provider integration where suitable.

## Implementation sequence after review

1. Establish tokenizer/template compatibility and explicitly configure/verify Ollama limits.
2. Define persisted context state and a migration that preserves existing sessions.
3. Add request assembly and preflight budgeting without destructive history changes.
4. Add bounded summary generation, atomic replacement, and failure handling.
5. Integrate automatic checks, manual command queuing, and SSE/UI states.
6. Validate long sessions, repeated compaction, and restart recovery before declaring the feature complete.

## Required verification

- Token counts include system instructions, templates, tool definitions, arguments, and results; compare against provider-reported input usage.
- Requests stay within the configured effective window with output reserve and safety margin.
- Compaction works inside a multi-step run, not only between user messages.
- Summarization requests themselves fit their budgets; chunking and retry work remain bounded.
- No orphaned tool results or incomplete tool-call groups enter a reconstructed prompt.
- Critical goals, constraints, file evidence, and verification outcomes survive repeated compaction.
- A failed or interrupted compaction leaves the transcript and prior active context intact.
- Restart restores the committed summary and coverage without skipping or duplicating exchanges.
- `/summarize` follows the idle/active safe-boundary rules and failures remain visible.
- SSE accurately reports lifecycle states and usage remains separate from occupancy.
- Original transcripts remain locally available and outside repository tool roots.

## Details to resolve during implementation

- Compatible tokenizer artifact, dependency, licensing, and local distribution/cache strategy.
- Exact prompt rendering parity with Ollama, especially the installed Liquid tool-call template.
- Summary schema, size target, recent-exchange retention policy, and bounded chunk/retry limits.
- Storage schema, transactional update strategy, and coordination of concurrent compaction requests.
- SSE payloads, command handling, and recovery UI.

These details must be made explicit during implementation; they are not already implemented or validated.
