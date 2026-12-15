# Model-provider implementation plan

**Status** — OpenRouter and DeepSeek are wired into the backend with fixture coverage.
The [API documentation](API_Documentation.md#post-sessions) describes the available
routes and setup. Both request thinking by default, with provider continuation
stored in local transcripts. Live provider acceptance and desktop setup remain
pending.

**Goal** — Let a user run a Harness session on local Ollama, through OpenRouter with their own key, or directly through OpenAI, Google Gemini, xAI (Grok), and DeepSeek. Keep the same agent loop, local tool registry, transcript, and desktop experience across those routes.

**Start building** — Jump to the [hands-on milestones](#5-hands-on-milestones). Each milestone ends with something you can run or demonstrate.

## 1. What the checkout already provides

| Surface | Current behavior | Required change |
| --- | --- | --- |
| [Model protocol](../src/harness/providers/model_protocol.py) | `generate(messages, on_token=...)` returns a Harness `Message`. | Keep this the first adapter seam. Add an internal mechanism for replay data when a provider requires it. |
| [Agent runtime](../src/harness/runtime.py) | Owns the model/tool loop, per-turn step and time budgets, transcript events, and token aggregation. | Preserve one generation per step and keep tools behind the existing registry. Give the runtime normalized failures and optional context services. |
| [Runtime factory](../src/harness/api/runtime_factory.py) | Constructs Ollama and wires Liquid-specific preflight and compaction. | Resolve the session's provider and construct that provider's components. |
| [Session requests](../src/harness/api/schemas.py), [store](../src/harness/api/store.py), and [replay](../src/harness/session_events/replay.py) | Accept only the default Liquid model. Storage records a model string, and replay can replace other model strings with the default. | Persist the provider and model together. Scope Liquid-specific fallback to legacy records before enabling new routes. |
| [Model context endpoint](../src/harness/api/routes/models.py) and [compactor](../src/harness/memory/context_compaction.py) | Read Ollama metadata and use Ollama's request format, Liquid tokenization, and schema generation. | Expose provider-specific context measurements and structured generation explicitly. |
| [UI preferences](../ui/src/config.ts), [Settings](../ui/src/App.tsx), and [session hook](../ui/src/hooks/useHarness.ts) | Use a single built-in model choice. | Load selectable models from the backend and keep a separate default for new sessions. |

The current integration is Ollama with Liquid LFM. OpenAI-compatible describes a wire format used by several cloud APIs. It is a useful place to share transport code.

## 2. Architecture and ownership

~~~mermaid
flowchart LR
    UI[Tauri and web UI] --> API[FastAPI]
    API --> Store[Session and transcript]
    API --> Factory[Runtime factory]
    Factory --> Registry[Provider registry]
    Registry --> Keys[Local credential store]
    Registry --> Adapter[Selected model adapter]
    Factory --> Runtime[Agent runtime]
    Runtime --> Adapter
    Runtime --> Tools[Local tool registry]
    Runtime --> Context[Optional context services]
    Adapter --> Endpoint[Ollama or selected cloud API]
~~~

- **Provider** is the service Harness contacts and authenticates with. **Model ID** is the exact identifier that service accepts. Gemini through OpenRouter and Gemini through Google directly are different connections with separate credentials, capabilities, and billing.
- **Provider registry** is an explicit map for `ollama`, `openrouter`, `openai`, `google`, `xai`, and `deepseek`. It owns provider construction, catalog access, and credential verification. Add entries when their adapters are ready.
- **Adapter** serializes canonical messages and tool schemas, handles upstream streaming and errors, and returns an assistant message with complete tool calls and normalized usage. Share HTTP/SSE framing and Chat Completions assembly where fixtures demonstrate common behavior. Keep request options, finish states, and continuation rules in the individual adapters.
- **Runtime** owns conversation flow, authorization of local tools, step/time budgets, and application events. It can ask for context services through injected functions. It treats provider continuation data as opaque.
- **Catalog** describes a particular provider and model pair. Capabilities such as tool calling, structured output, and input counting are evaluated for the model, endpoint, and supported mode. Unknown is a distinct state. The coding-agent picker requires verified tool support.

Start with the current synchronous `Model` seam and `httpx`. The two independent streams are upstream provider → adapter and Harness SSE → UI. The UI consumes normalized Harness events and the upstream wire format stays in the backend.

### Data contracts

| Contract | Proposed shape and semantics |
| --- | --- |
| Model selection | `provider` plus existing `model` string, exposed consistently in API and UI. Provider-specific legacy aliases are handled by that provider. Preserve case, namespace, and suffix for cloud IDs. |
| Model descriptor | Provider, model ID, label, capability flags, context and output limits when known, source and freshness of metadata, and pricing when available. Remote publication of a capability is a discovery hint. A model is ready for the coding-agent picker once the required tool-loop contract is verified for that route. |
| Generation | Canonical messages in, assistant text and validated call proposals out, optional token deltas during the call. The result may also carry normalized finish state, optional request ID and served model, and fields needed for existing usage accounting. |
| Provider continuation | A versioned, private payload associated with an assistant message and its provider, requested model, and protocol version. Add persistence when a chosen mode demonstrably needs replay across a restart. Support ordered provider items or parts when replay requires their exact association and ordering. |
| Context measurement | Distinguish request preflight, last call reported usage, catalog capacity, and unavailable data. A snapshot carries the model pair and provenance. Separate input and output limits when the API provides them. |
| Failure | Stable Harness error code, readable message, and optional retry-after and sanitized request ID. Preserve provider detail only when safe to surface. |

Keep cumulative usage across model changes. Per-call usage can be incomplete, and absent numeric values stay unknown. Track any later provider-reported cost separately from token counts and catalog price estimates.

### Session lifecycle and model switches

1. Add `provider` with `ollama` as the legacy default. Retain the existing string `model` and accept old Ollama request bodies. A cloud provider requires an explicit model ID. A legacy patch without a provider resolves against the session's current provider.
2. Store the pair in the `SESSION_STARTED` header and `SESSION_UPDATED` payload. Cover `SESSION_IMPORTED` and replay allowlists. Apply the old Liquid fallback only to records that predate provider selection. Legacy data stays readable without rewriting JSONL. Unknown or retired modern selections remain visible and produce an actionable error when used.
3. Use the existing run guard when updating a pair. Validate the whole selection, then persist one update and clear the old model's context snapshot. Capture the selected pair and credential for each run before generation. Define key removal or rotation to apply on subsequent runs.
4. For the first release, let users switch freely in empty sessions. For a conversation with history, offer to start a new session using the selected pair. This avoids silently sending existing history to a new service and avoids rebuilding provider-specific tool state. Review same-session transfer as a separate decision if it becomes important.
5. If a route needs continuation across requests, persist the minimum replay data needed for that mode alongside the durable assistant entry. Keep it out of public session payloads, live SSE, logs, and ordinary exports. Scope replay to the originating provider and model. When data is missing or incompatible, recover at a complete boundary only when the adapter can prove that replay remains valid. Otherwise return a clear recovery path.

## 3. Integrations and support levels

Pick an explicit model for each live acceptance run. Model availability, prices, and endpoint support are release-time checks.

| Route | Initial API | What proves support |
| --- | --- | --- |
| **Ollama** | Existing local adapter | Existing Liquid inference, tool loop, exact preflight, and manual compaction pass through the new factory. |
| **OpenRouter** | OpenAI-compatible Chat Completions | A selected free model completes a streamed local-tool turn. A selected paid route is verified separately with authorized credits. Catalog IDs preserve `:free`. Verify tools and structured-output requirements against eligible upstream routes. |
| **OpenAI direct** | Responses API proposed | Stream text, correlate function calls and function outputs, and continue with locally owned history. Test stateless replay with `store: false` for supported models and preserve required reasoning items if enabling reasoning models. |
| **Google Gemini direct** | Gemini Developer API with native GenerateContent proposed | Map system instructions, content parts, tool calls and responses, and usage. Test parallel call correlation and thought-signature replay on the chosen model. Verify count-token coverage before labeling preflight exact. |
| **xAI direct** | Responses API proposed | Verify eligible Grok models, request parameters, function call/output IDs, streamed arguments, usage, and replay against xAI fixtures. Reuse Responses framing and item assembly with OpenAI where both fixture sets agree. |
| **DeepSeek direct** | Chat Completions with non-thinking mode proposed first | Verify explicit mode, tool-call/result replay, stream termination and usage. Add thinking-enabled tools separately after validating and deciding how to retain required `reasoning_content`. |

See [OpenRouter Chat Completions](https://openrouter.ai/docs/api/api-reference/chat/send-chat-completion-request), [OpenRouter routing](https://openrouter.ai/docs/guides/routing/provider-selection), [OpenAI function calling](https://developers.openai.com/api/docs/guides/function-calling), [OpenAI reasoning and replay](https://developers.openai.com/api/docs/guides/reasoning), [Gemini function calling](https://docs.cloud.google.com/gemini/platform/models/tools/function-calling), [Gemini thought signatures](https://docs.cloud.google.com/gemini/platform/models/capabilities/thinking/thought-signatures), [Grok function calling](https://docs.grok.com/developers/tools/function-calling), [Grok Responses migration](https://docs.grok.com/developers/model-capabilities/text/comparison), [DeepSeek Tool Calls](https://api-docs.deepseek.com/guides/tool_calls/), and [DeepSeek thinking mode](https://api-docs.deepseek.com/guides/thinking_mode/).

### Streaming and tools

- Assemble fragmented calls by their protocol index or ID, preserving their order and upstream correlation. Wait for successful completion before releasing a tool batch to the runtime. Reject invalid JSON, missing names, duplicate IDs, and incomplete calls as protocol failures before local execution.
- When a provider omits a call ID, use a stable Harness ID with an adapter-owned mapping back to that provider's response format. Keep all tool results paired with their original calls, including tool failures. Cover multiple calls to the same tool.
- Run tools through the existing registry. Preserve validation, workspace isolation, edit permissions, execution ordering, timeouts, and skipped-call events. Treat optional provider-hosted tools as a separate feature.
- Decode usage-only terminal chunks, refusal, output limits, context overflow, and errors after text has streamed. Partial display text is distinguishable from a completed assistant message. An interrupted tool batch executes zero tools from that response.
- Preserve the current deadline and worker cleanup semantics. Use bounded network timeouts, close the upstream stream on cancellation where supported, and release the run/client only when the worker is idle. Avoid automatic resubmission in the first release when a request may have been accepted or a local tool may have run.

### Context and compaction

1. Preserve Ollama's existing effective allocation, pinned tokenizer, per-step preflight, and structured compaction. Move provider-specific wiring out of shared construction as each seam is extracted.
2. For the first cloud release, show catalog capacity and last-call reported usage separately. Exact preflight is an advertised capability only when measurement covers the actual encoded request, including instructions, history, tool schemas/results, and protocol state. The catalog limit never implies a measured request. Keep the existing project decision against silent approximate token counts. [Current context design](session-context-management-design.md) · [Gemini token counting](https://ai.google.dev/gemini-api/docs/tokens)
3. Normalize upstream context rejection and preserve usable history. Use the existing history projection and complete tool-exchange boundaries. Display the compaction action only for a model with the required counting/budget and structured-generation support. Expose an explicit unavailable state in the API for direct callers.
4. Extract prefix selection and summary validation from Ollama-specific rendering only when introducing a second implementation that can validate the abstraction. Drive compaction via two capabilities: measure the candidate request and generate a validated `ContextCompaction` under an output budget with tools disabled. Use the selected route by default. An alternative summary provider requires an explicit data destination and billing decision.
5. Commit a summary only after successful schema validation and a successful check of the rebuilt request. Preserve source message boundaries, the pending user prompt, and all recent complete tool exchanges. A failed summary leaves the previous working context usable. Verify restart and repeated compaction. A provider whose continuation protocol cannot replay the compacted history keeps compaction disabled.

## 4. Credentials, billing, and desktop behavior

### Key lifecycle

- First prove each route using a backend environment credential. Example names are `OPENROUTER_API_KEY`, `OPENAI_API_KEY`, `GEMINI_API_KEY`, `XAI_API_KEY`, and `DEEPSEEK_API_KEY`. One configured connection per provider is sufficient for the first release.
- For desktop entry, use an OS credential store accessible to the local backend and a credential store interface with an in-memory test substitute. Prefer a saved desktop credential over a developer environment value and show the active source. If clearing the saved key reveals an environment credential, make that visible. Keep environment secrets scoped away from subprocesses launched for tools and checks.
- Keep keys out of React preferences, JSONL, tool context, logs, metrics, diagnostics, and exports. Keep the input transient and clear it after save. Send keys only to the registered provider origin over TLS. Use fixed destinations for cloud providers in the first release and prevent cross-origin credential forwarding.
- Treat credential management and cloud inference as privileged operations of the local app. The current FastAPI CORS configuration controls browser access. Establish an authenticated local bridge before exposing cloud inference through the GUI. Limit earlier live checks to an explicitly launched developer harness with an authenticated test entry point. A proposed desktop implementation is a per-launch credential shared by the desktop host and backend, with key-management commands scoped to the app window and authenticated requests for cloud runs. Confirm how the current separate backend process receives the launch credential in development and in packaged operation. Even with loopback binding, test direct unauthenticated callers and requests from unrelated browser origins. [Current API wiring](../src/harness/api/app.py) · [Tauri capabilities](https://v2.tauri.app/security/capabilities/)
- **Test connection** establishes a credentials result separately from model eligibility. Prefer a lightweight authenticated discovery/key endpoint where it proves the intended claim. Clearly label a test that would make a billable inference call. Return only connection status, source, and a sanitized error.

### Catalog and cost

- Load a backend catalog per provider. Use a provider endpoint where available, optional curated capability overrides, and a short cache. Keep model availability, capability checks, and credentials as separate states. A stale cache can populate labels while unavailable or unverified selections carry an explicit status. When a model is removed, keep saved sessions readable and offer an explicit replacement.
- Start OpenRouter with explicit model IDs. Use the catalog to show Free or Paid where verified, and Unknown when pricing cannot be established. Keep IDs, model family, and API route visible in the picker. Direct connections use their own provider account and billing.
- The same OpenRouter key serves both free and paid calls. Treat a selected free model as free-only. Keep automatic cross-model fallback out of the first release, require eligible upstream endpoints, and verify any price constraint on the route before offering a free-only guarantee. A quota or availability failure surfaces in the UI with an explicit choice to switch. [OpenRouter models](https://openrouter.ai/docs/api/api-reference/models/get-models) · [Free variants and rate limits](https://openrouter.ai/collections/free-models/) · [Provider selection](https://openrouter.ai/docs/guides/routing/provider-selection)
- Explain that a single user turn can make several model calls, including follow-ups after tools. Preserve per-turn step and time limits. A model's advertised price is separate from actual cost, and a local estimate is separate from a provider-enforced spending cap. A user selecting a paid route should see the provider and model before sending.
- For a cloud-backed session, identify the destination before the first run. Conversation history, selected skill instructions, and workspace tool results can become part of the request. The tool registry still owns which local actions are available.

### Proposed API and UI

| Surface | Proposed behavior |
| --- | --- |
| `GET /providers` | Return supported connections and safe capability and credential status. |
| `GET /models?provider=...` | Return the provider catalog and metadata freshness. |
| `GET /models/context?provider=...&model=...` | Keep the old Ollama query working. Expose capacity, active allocation where applicable, and supported measurement independently. |
| `POST /sessions` and `PATCH /sessions/{id}/model` | Accept a provider/model pair, with legacy Ollama input support and existing busy handling. |
| `GET /sessions/{id}/context` and compaction | Return provider identity and measurement availability. Reject an unsupported compaction request with an actionable error. |
| Desktop Settings and composer | Connect, test, replace, or remove a key via the authenticated bridge. Select a default for new sessions. Show the active provider/model, rate-limit or billing errors, and context capabilities. Persist only the non-secret selection in preferences. |

Use stable error categories for missing/invalid credentials, inaccessible model, unsupported capability, exhausted balance or spend limit, throttling, context overflow, timeout, upstream failure, and malformed stream. HTTP validation uses existing route semantics where applicable. Once streaming begins, deliver the failure through the existing Harness event/error flow and close the turn cleanly. Distinguish an HTTP error before stream start from an SSE failure during a run. [OpenRouter error examples](https://learn.openrouter.ai/courses/first-request/when-a-request-fails)

## 5. Hands-on milestones

Take one milestone at a time. Before changing code, predict what the verification step will show. After it passes, keep one piece of evidence for review, such as a passing test, two session responses that match across a restart, or a Tauri demo. Use the architecture sections when a build step needs a design decision.

### M1. Make a model selection survive replay

- [ ] **Build.** Add the provider field to `Session`, then follow it through request validation, the store, JSONL replay, and API/UI types. Keep Ollama as the only registered provider while you make this change. Apply the proposed rule for model changes after agreeing on it in review.
- [ ] **Prove it.** Load a legacy transcript without a provider, create a new session, and retrieve both after process restart. Compare the returned pair and inspect the new session header. Cover imported JSONL, an empty-session update, a busy update, and an unknown provider. Start with `uv run pytest -q tests/unit/test_session_metadata.py tests/unit/test_legacy_session_import.py`.
- **Review question.** Which part of replay could reset a valid model after the API successfully saved it?

### M2. Run the same Ollama session through the provider registry

- [ ] **Build.** Move Ollama construction, context hooks, and cleanup behind the registry. In an existing runtime test, use a fake `Model` that requests one local test tool and then returns a final message. Follow its output through the runtime and SSE.
- [ ] **Prove it.** The fake completes the turn without network access. The Ollama regression checks cover preflight, compaction, normal completion, timeout, and worker cleanup. Start with `uv run pytest -q tests/unit/test_runtime_advance.py tests/unit/test_ollama_preflight.py tests/unit/test_context_compaction.py tests/unit/test_api_messages_sse.py`.
- **Review question.** Who owns the tool call ID, argument validation, execution, and the decision to make the next model call?

### M3. Stream one OpenRouter reply through FastAPI

- [ ] **Build.** Add the OpenRouter adapter and its environment key in the developer harness. Use a single explicit model ID and an HTTP fixture with split text chunks, a terminal usage chunk, and a separate authentication failure. Wire the adapter through the registry and the existing messages endpoint.
- [ ] **Prove it.** See text deltas followed by a completed assistant message through the regular Harness SSE stream. Check reported usage and repeat with the authentication failure. An optional authenticated developer smoke test uses a free model and a synthetic prompt.
- **Review question.** How can you tell from the test output whether a failure happened in the upstream stream or the Harness SSE stream?

### M4. Complete an OpenRouter tool turn and reopen it

- [ ] **Build.** Translate tool definitions, assemble fragmented call arguments, and serialize the correlated result. Extend the same fixture with two interleaved calls, a truncated stream, and a second model response that consumes the tool results. Add context availability and free/paid catalog metadata for the first supported choices.
- [ ] **Prove it.** Ask the model to use a read-only tool against a synthetic workspace. Observe the tool request, execution, result, and final answer. Restart and send a follow-up on the same session. Simulate rate limiting on the free route and check that the selected model stays fixed. The truncated response must execute zero tools. Keep any live paid smoke test opt-in.
- **Review question.** What evidence marks a streamed tool proposal as complete enough to hand to the runtime?

### M5. Connect and use OpenRouter from Tauri

- [ ] **Build.** Add the authenticated desktop/backend bridge, credential store, connection controls, and model picker. Use the API and SSE flow from M3–M4. Show the active route, pricing category, and connection errors.
- [ ] **Prove it.** Set a key, select a free model, complete a tool turn, restart the app, and reopen the conversation. Verify the key stays out of preferences and JSONL. Check key replacement/removal and a rejected unauthenticated loopback call.
- **Review question.** After saving a key in Tauri, which processes can access it and what authorizes each privileged request?

### M6. Repeat the tool-turn milestone for each direct provider

- [ ] **OpenAI.** Add one Responses model. Capture the function call and correlated output in a fixture, then verify a second turn with the selected replay mode.
- [ ] **Google Gemini.** Add one native Gemini model. Trace function-call and function-response parts through a parallel-call fixture and preserve the parts required for continuation.
- [ ] **xAI.** Add one Grok Responses model. Run the Responses contract against its fixtures and share only the behavior the OpenAI and xAI fixtures both demonstrate.
- [ ] **DeepSeek.** Add one Chat Completions model in non-thinking mode. Verify result correlation and terminal usage with its own fixture. Review thinking mode separately before enabling it.
- **Prove each route.** Pass text streaming, a local tool turn, continuation after restart, and one failure case. Document the exact tested model and mode. Repeat the desktop smoke test for any route exposed in the picker. Live tests are opt-in.
- **Review question.** Which wire-format differences did this provider require you to handle inside its adapter?

### M7. Enable context features where you can measure them

- [ ] **Build.** Start with one cloud model. Show catalog capacity and last-call usage with their source labels, then validate a preflight counter against actual requests with tool definitions and tool results. Add structured compaction once that route can measure the rebuilt request and replay it.
- [ ] **Prove it.** Grow a conversation until context becomes limiting. Show before/after measurements, restart with the summary, and verify the original transcript still replays. Exercise a failed summary, repeat compaction, and check the unavailable state on a route without the required capabilities.
- **Review question.** Which tokens can the previous response's usage count tell you about, and which could have been added since then?

### M8. Verify the release through normal entry points

- [ ] **Build.** Update `docs/API_Documentation.md` and setup docs with the tested model matrix, key setup, billing behavior, and context support. Keep picker availability aligned with the matrix.
- [ ] **Prove it.** Run the backend suite and UI build. From a packaged Tauri launch, open an old local session, start a cloud session, complete a tool turn, and verify recovery from a connection failure.
- **Review question.** Which exact provider, model, mode, and capabilities does your evidence support claiming?

### Test matrix

| Layer | Cases |
| --- | --- |
| Adapter contract | Text stream, multi-call interleaving, split JSON, result pairing, provider-required continuation, usage-only chunks, missing usage, refusal, length limit, malformed/incomplete output, and mid-stream errors. Use sanitized HTTP/SSE fixtures. |
| Runtime and SSE | Model → tool → result → final answer, tool execution errors, multi-step accounting, timeout before and after partial output, no execution from an incomplete response, retry with already-recorded results intact, and no session overlap during cleanup. |
| Storage and API | Legacy headers/imports, model change on empty session, provider/model pair after restart, unavailable saved model, stale context removal, invalid/unauthorized connection, busy session, and no leaked continuation/credential fields in public output. |
| Credentials and costs | Redaction in logs and failures, OS store lock or failure, credential rotation, subprocess environment, unauthenticated loopback requests, sensitive redirects, free-model exhaustion, no silent paid fallback, and missing cost fields. |
| Context and Tauri | Accurate source labels and disabled states, Ollama compaction regression, Settings after app restart, active model indicator, saved sessions, and one real tool-backed response. |

Use deterministic fixtures in CI. Live checks use synthetic prompts, a benign test tool, low output limits, and dedicated test keys when available. Capture the tested provider, exact model ID, date, mode, and observed capabilities. Billable live checks require explicit authorization. Disablement of a route should leave the local transcript and Ollama workflow available; a disabled cloud session retains its original selection so it can be re-enabled or deliberately replaced.

## 6. Review checkpoints

Start the walkthrough with M1. The question to settle is whether a session's provider/model pair can change once history exists. The proposed rule is **start a new session when changing an established conversation's model**. It makes the destination of existing prompts and tool outputs predictable and gives provider-specific continuation an explicit lifetime.

Then review the adapter boundary, the first OpenRouter tool loop, the desktop credential flow, each direct provider in turn, and finally compaction. Decisions in this plan are proposals until reviewed. Provider documentation informed the design. Live credentials, model availability, and tool-loop compatibility still need validation at the relevant stage.
