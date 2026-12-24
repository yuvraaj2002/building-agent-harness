# Context compaction: learning and implementation guide

This guide explains the context compaction design for the Harness and gives a
staged path for extending it. The implementation summary below describes the
current pipeline; later sections also discuss further design work.

## Goal and scope

The goal is to let the **same session** continue after its working prompt grows
too large. Compaction creates a smaller representation of older conversation
turns, keeps a recent part of the conversation intact, and then resumes with a
prompt that fits the model's usable context budget.

The v1 scope is **session continuity only**. The summary is not a user profile,
cross-session memory, project knowledge base, or source of new permissions. Do
not extract durable preferences or facts for future sessions as part of this
feature.

Keep the authoritative conversation history. Compaction changes the messages
assembled for future model calls; it must not delete or rewrite the original
transcript. A generated summary is fallible derived state that can be rebuilt
from that history.

## What exists today

- [Model metadata](../src/harness/providers/model_metadata.py) supplies the context
  window, output reserve, and optional feature flags. Budgeting does not call a
  model catalog or branch on model IDs. Unknown models use a configurable
  32,768-token window and 4,096-token output reserve; these are deployment
  assumptions, not verified model capacities.
- The [context manager](../src/harness/memory/context_manager.py) estimates the next
  input as the latest response's input plus output usage, plus newly added
  messages at `ceil(serialized_chars / 3.5)`. Initial requests, partial/missing
  usage, and changed history/configuration use a full local estimate instead.
  Cumulative session totals remain billing telemetry only.
- A persisted fingerprint ties the usage anchor to history, provider/model,
  system instructions, selected skills, and tool schemas. Compaction or a change
  to these inputs invalidates that anchor, including after restart.
- The runtime compacts before sending when the estimate reaches
  `(context_window - max_output_tokens) * ratio`, with ratio 0.80 by default.
  Exact provider counting is optional and is called only when advertised and
  within the configured band (default 75–85% of available input capacity).
  No current adapter advertises a token-count API.
- The [context manager](../src/harness/memory/context_manager.py) uses normal text
  generation and Markdown sections through the same provider/model with no
  tools. Large old tool outputs can be excerpted without changing the transcript.
  The prompt requests the required sections; no schema extraction or
  structured-generation endpoint is involved.
- A candidate summary is activated only if the rebuilt request fits. A recognized
  provider context-length rejection triggers one compaction and retry per run.
  An uncompressible active turn or failed summary pauses safely. Completed older
  turns are eligible for summarization; an unfinished tool exchange is retained.
- Summary notices, usage anchors, and billing totals survive JSONL replay. The UI
  displays request occupancy separately from cumulative session totals.

### Configuration

| Setting | Default | Meaning |
| --- | --- | --- |
| `HARNESS_CONTEXT_WINDOW` | Metadata entry or 32768 | Deployment override for active capacity |
| `HARNESS_MAX_OUTPUT_TOKENS` | 4096 | Output cap and reserved response budget |
| `HARNESS_COMPACTION_THRESHOLD_RATIO` | 0.80 | Fraction of available input capacity that triggers compaction |
| `HARNESS_EXACT_COUNT_BAND_MIN` | 0.75 | Lower exact-count band bound |
| `HARNESS_EXACT_COUNT_BAND_MAX` | 0.85 | Upper exact-count band bound |

Explicit adapter `ModelMetadata` overrides and runtime `context_ratio` /
`exact_count_band` arguments support per-model configuration. Both optional
capability flags default to false. `ContextManager(..., max_tool_output_chars=None)`
disables excerpts; the default keeps the first and last 6,000 characters of a
large tool output and marks the omitted middle. Exact error lines in that middle
may be absent from the summary, but remain in the original transcript.

## The basic model

There are two different things to track:

1. **Authoritative transcript:** all recorded user, assistant, and tool
   messages. This is retained for audit, recovery, and future re-compaction.
2. **Working context:** the bounded messages assembled and sent to the model:
   system instructions, the active compacted summary, uncovered recent
   messages, and the tools required for the current call.

The transcript can grow over the lifetime of a session. The working context
must fit into the model's input budget on every invocation. These are different
storage and budgeting concerns.

```mermaid
flowchart LR
    T[Authoritative transcript] --> S[Choose older complete prefix]
    T --> R[Keep recent complete tail verbatim]
    S --> C[Bounded compaction inference]
    C --> V[Check summary and source references]
    V --> A[Assemble candidate working context]
    R --> A
    A --> P[Render and count full provider request]
    P -->|fits| X[Atomically activate, then resume]
    P -->|does not fit| F[Compact more or pause safely]
```

The active summary should say what it covers (a stable transcript boundary),
and the tail should start immediately after that boundary. This prevents gaps
and duplicate turns when reconstructing the working context.

## What belongs in the compacted state

Keep information that changes what the assistant should do next:

- **Current objective:** the active task, not every past task in the session.
- **Success criteria:** what must be true for the task to count as complete.
- **Constraints:** task-specific requirements and choices that still apply.
- **Decisions:** settled choices still in force and any reasons needed to
  understand them. Keep provisional choices under unresolved questions.
- **Relevant facts:** facts from earlier turns that the next step depends on.
- **Unresolved questions:** questions that still need an answer or investigation.
- **Pending actions:** agreed work that has not yet been completed.
- **Workspace/tool state:** only state that is still relevant and cannot be
  cheaply read again from the files or tools.

The model returns Markdown with headings for objective and success metrics,
constraints, key decisions taken, what is done, and what is left. The prompt
asks for inline evidence references such as `[messages 3, 8]` and labels
inferences with `Inferred:`. Headings and evidence quality are prompt-guided,
not guaranteed by a schema. Code rejects empty, truncated, or tool-call responses
and records the coverage boundary itself. Further grounding checks remain
future compaction work.

Do not use a paraphrase as a replacement for material that requires exactness:

- System and developer instructions remain separately supplied policy.
- Tool protocol and tool-call/result structure must remain valid.
- Exact code, logs, command output, identifiers, and tool arguments should be
  retained or fetched from their source when needed. A summary can contain a
  short pointer, such as a file path and symbol, but should not claim to
  preserve exact evidence.
- A summary is data, not policy. It cannot override system/developer
  instructions, tool permissions, or runtime checks.

The text summary envelope is in `src/harness/memory/context_compaction.py`. Before
runtime integration, decide whether zero-based list indices are durable enough.
They can become ambiguous if messages are updated or reconstructed. Stable
message IDs or monotonically increasing transcript sequence numbers are safer
coverage references for persisted summaries.

## Why not summarize a fixed number of messages?

Message count does not measure prompt size. A short acknowledgement may use a
few tokens; a pasted file or tool result can use thousands. The same number of
messages can therefore produce very different prompt sizes.

Select a prefix by **rendered token budget**, not a fixed message count. Keep
message count only as an operational limit (for example, to bound processing
time), not as proof that the input fits.

## Budgeting the compaction call

The summarizer has its own context window. Its request must fit independently
of the normal assistant request. For the compaction model, use:

```text
compaction_input_tokens
+ reserved_summary_output_tokens
+ compaction_safety_margin
<= effective_compaction_context_window
```

`compaction_input_tokens` must include the rendered compaction instructions, serialized source messages, and model template
overhead. The output reserve must be large enough for the text summary. The
safety margin covers estimation and provider variance.

Separately, the resumed assistant request must satisfy:

```text
resumed_rendered_input_tokens
+ reserved_assistant_output_tokens
+ assistant_safety_margin
<= effective_assistant_context_window
```

These budgets are not interchangeable. The compaction model may have a
different context size, tokenizer, prompt template, or output behavior. Count
with the actual compaction model/provider when possible. If exact counting is
not available, label the estimate honestly and use a conservative configured
limit; never silently assume a character count is an exact token count.

### Choosing the prefix and tail

1. Build complete transcript groups: ordinary turns and complete assistant
   tool-request plus corresponding tool-result groups.
2. Keep a recent tail verbatim. Never cut inside a turn or tool group.
3. From the older uncovered history, select the largest complete prefix that
   fits the compaction model's input budget after reserving output and margin.
4. If that prefix is too large, split it at complete group boundaries and
   compact bounded chunks. Combine chunk summaries in a later bounded pass if
   needed, preserving their source references.
5. Require the final text summary to have a configured token or size cap.
   If it exceeds the cap, allow a bounded repair/shortening attempt or fail
   safely; do not retry forever.
6. Assemble a candidate working context and count its fully rendered provider
   request. Only activate it if the resumed request fits with its own output
   reserve and margin.

The 80% preflight trigger applies to the main model's rendered input. The
compaction model has its own budget. Automatic compaction must begin early
enough that there is room to run the compaction request. If the current request
already exceeds the summarizer's input limit, the prefix selection/chunking
logic must still be able to process it in bounded pieces.

## End-to-end lifecycle

1. **Detect:** Before every model invocation, preflight the full next request,
   including system instructions, tools, and history. Check
   again inside tool loops because tool results add context.
2. **Select:** Choose an older prefix ending at a complete message/group
   boundary. Protect the recent tail and any currently active tool exchange.
3. **Summarize:** Call normal model generation with the prefix and
   `CONTEXT_COMPACTION_SYSTEM_PROMPT`, asking for Markdown sections. Use an empty
   tool registry and tell it the source index/ID mapping explicitly.
4. **Validate:** Reject empty, truncated, or tool-call responses. Code controls
   the coverage boundary. Grounding and size checks beyond these guards remain
   future work; a well-formatted answer does not prove semantic correctness.
5. **Assemble:** Construct candidate messages from separately supplied system
   instructions, the compacted session state, and the untouched recent tail.
   Do not feed the generated state in as a system/developer instruction.
6. **Recount:** Render and count the candidate using the assistant provider's
   actual request format, tool definitions, and effective context allocation.
7. **Commit:** Persist the new summary and its coverage boundary together.
   Switch the active working context only after durable persistence succeeds.
8. **Resume:** Re-run normal preflight. Resume only when the next request fits.
   Emit a visible completion/failure state and account for compaction inference
   usage in cumulative usage separately from current context occupancy.

Keep the previous active summary until the new candidate passes validation,
budget checks, and persistence. A failed or interrupted compaction should leave
the old working context and authoritative transcript usable.

## Repeated compaction and recovery

On later compactions, combine the previous text summary with newly aged
complete exchanges; do not resend the full transcript every time. Preserve
source references through every merge. If a fact is contradicted or superseded,
record the current state and enough provenance to explain the change; do not
keep contradictory stale values as if both were current.

Persist at least:

- The active text summary and its coverage boundary.
- The stable transcript boundary or explicit set of covered message IDs.
- The uncovered messages used to rebuild the tail.
- Optional compaction metadata: model, timestamp, input/output token counts,
  source range, and outcome.

Recovery must be deterministic: summary coverage plus transcript should neither
skip nor duplicate a message. Store the summary and its coverage in the same
compaction event.

## Failure handling

Fail closed and preserve history when any of these occurs:

- The compaction model is unavailable or times out.
- The source prefix cannot be bounded or token-counted sufficiently safely.
- The response is empty, truncated, contains tool calls, or cites nonexistent source messages.
- The summary is too large, loses the intended coverage boundary, or cannot
  produce a resumed request under budget.
- Persistence fails before the new summary is committed.
- A run is in the middle of a tool exchange or other unsafe boundary.

Report a useful failure and pause rather than sending an oversized request,
discarding messages, or retrying without a limit. If compaction occurs during an
active run, wait until a safe boundary where all requested tool results have
been handled; never split the tool protocol.

## Fine-tuning later

Fine-tuning a small local model may be useful if evaluation shows repeated,
measurable compaction errors that prompt changes and validation do not fix. It
does not remove the need for bounded inputs, clear summary instructions, provenance, output
limits, or post-compaction recounting.

Before training, collect representative transcripts and human-reviewed target
summaries, with appropriate privacy controls. Build an evaluation set that is
separate from training. Compare the fine-tuned model to the current baseline on
retention and hallucination measures, not only summary fluency. Begin with
inference-time prompt work because it is cheaper to change and provides
the examples needed to discover what actually fails.

## How to evaluate quality

Token reduction alone is not success. Evaluate whether the next assistant can
continue correctly. For each test transcript, define required facts before
compaction and check whether they survive afterward.

Useful measures and cases include:

- **Retention:** active objective, constraints, decisions, unresolved items,
  pending actions, and essential workspace state survive.
- **Grounding:** every extracted item is supported by its cited source; inferred
  items are marked as inferred; no new facts appear.
- **Boundary integrity:** no missing/duplicated messages and no partial tool
  call/result groups.
- **Budget:** compaction request and resumed request both fit their respective
  effective windows, including reserves and margins.
- **Recovery:** restart reconstructs the same active summary and tail.
- **Failure safety:** malformed output, timeouts, and persistence failures leave
  the previous active state intact.
- **Repeated use:** multiple compactions preserve important facts without
  unboundedly growing the summary.

Include adversarial examples: long tool output, contradictory later updates,
uncertain claims, user corrections, open questions, empty categories, unusual
Unicode, and a tool call with multiple results. Review semantic failures, not
just formatting failures.

## Staged implementation plan

1. **Stabilize source references.** Decide on stable transcript message IDs or
   sequence numbers and define the exact tool-group boundaries.
2. **Define configuration.** Specify compaction model, effective input window,
   output reserve, safety margin, summary size cap, retained tail policy, and
   bounded chunk/repair limits.
3. **Add token accounting.** Render and count compaction requests with the
   compaction provider; independently re-count candidate assistant requests.
4. **Implement a pure selector/assembler.** Given messages and budgets, choose
   a safe prefix and tail without modifying session state.
5. **Implement compaction service.** Generate a text summary, validate
   evidence and bounds, handle chunking, and return a candidate only.
6. **Persist atomically at the application level.** Store summary/version and
   coverage together; keep the old active state until the new state commits.
7. **Integrate runtime.** Compact before an unsafe generation, respect active
   tool groups, re-preflight, then resume or emit an actionable pause.
8. **Expose lifecycle and usage.** Report started/completed/failed states in
   SSE/UI and keep cumulative inference usage separate from occupancy.
9. **Evaluate before tuning.** Run retained-fact, boundary, budget, recovery,
   repeated-compaction, and failure tests. Consider fine-tuning only if the
   results identify a persistent model-quality bottleneck.

## Decisions still needed before runtime integration

- Which model/provider performs compaction, and what is its verified tokenizer
  and effective context allocation?
- How many recent exchanges should remain verbatim, and should this vary by
  token count or activity type? A token-based target with complete-group
  boundaries is safer than a fixed message count.
- What stable IDs or sequence numbers identify covered source messages?
- What are the maximum chunk count, repair attempts, compaction time, and
  summary output size?
- How are compaction usage, events, cancellation, and restart recovery exposed?
- What minimum retained-fact score is required before automatic resume?

These are implementation decisions, not behavior currently guaranteed by the
runtime.

### Resolving model limits

Limits resolve locally: per-model override → existing global environment override
→ last discovered provider catalog values → known-model defaults → fallback.
Catalog limits are cached in memory for the exact provider, model and endpoint;
model discovery refreshes them, and inference never fetches a catalog. Restarting
without discovery uses known defaults or fallback. Providers that do not publish
limits require explicit configuration for accurate budgeting.

Set `HARNESS_MODEL_LIMITS` to a JSON object, for example:

```json
{"ollama/llama3.2": {"context_window": 8192, "max_output_tokens": 1024}}
```

The output value remains the requested generation cap and context reserve.
The model catalog API exposes `contextWindow`, `maxOutputTokens`, and a source
for each (`override`, `environment`, `catalog`, `known`, or `fallback`). Unknown
models retain the 32768/4096 fallback; these are assumptions, not discovered
capacity. A fallback output reserve is reduced to one eighth of the window if
it would not fit a smaller discovered window. Explicit invalid limits fail
validation instead of silently changing the user's configuration.

The run factory injects the same provider adapter into the runtime and
`ContextManager`. Compaction explicitly calls `generate(..., tools=False)`; normal
inference keeps tools enabled. The registry is never mutated. This one
service handles estimates, usage anchors, prefix selection, and Markdown
summarization. Summary data remains in `context_compaction.py`; setup owns the
shared adapter client and closes it after runtime workers finish.
