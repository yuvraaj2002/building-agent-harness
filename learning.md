# Agent harness learning notes

## Memory and context management

### The context window belongs to one model call

- Each call sends a freshly rendered prompt. Ollama renders system instructions, conversation history, tool definitions, tool calls and results, and chat template markers.
- Cumulative session usage counts tokens across calls. The same history can count again on each call, so that total cannot tell us how full the next prompt is.
- We ask Ollama to render the full prompt without running inference. We verify the loaded context allocation through `/api/ps` and use the smaller of that allocation and the configured 32,768-token window.
- We tokenize the rendered prompt with the pinned Liquid tokenizer, including the beginning-of-sequence token. The check is validated for one Liquid GGUF digest. Missing render or allocation data and an unverified tokenizer stop the call.

### The preflight check

- The previous policy counted a 4,096-token output reserve toward an 85% threshold. The current policy measures only the rendered input and triggers when it **exceeds 5%** of the effective context window.
- At 32,768 tokens, 1,638 input tokens are allowed and 1,639 triggers the pause. At exactly 5% on a window where that lands on a whole token, the call is allowed.
- `ContextWindow.should_compact()` counts the rendered prompt, compares it with the threshold, and returns a boolean. An optional callback supplies the token counts for the UI and event log.
- The runtime checks before each generation, including calls after tool results. A large response or tool result affects the decision when it appears in the next rendered prompt.
- The provider still caps generation at 4,096 tokens. The generation cap is independent of the compaction calculation.

Code references for [configuration](src/harness/memory/context_config.py), [the boolean check](src/harness/memory/context_management.py), [Ollama preflight](src/harness/providers/ollama_model.py), and [runtime orchestration](src/harness/runtime.py).

### What happens at the boundary

- Preflight publishes `context_updated`. If the check returns true, the runtime emits `compaction_required` and pauses before generation. The original history stays available.
- After successful generation, the runtime records the actual output usage and checks the provider’s reported input count against preflight. A mismatch or missing count stops the run before tool execution.
- SQLite holds the active conversation and the latest context measurement. The JSONL transcript records durable session events before UI forwarding. The transcript and event handler live in the [session events package](src/harness/session_events/README.md). Prompt construction currently loads history from SQLite.

### Agent turn pseudocode

The session already contains the user's message when `AgentRuntime.advance()` starts.

```text
for each allowed model step:
    copy the current session history
    if context preflight is enabled and the prompt exceeds the threshold:
        record the pause and generate a preview if configured
        end the turn

    call the model with the history
    record usage and verify token counts if preflight is enabled
    if verification fails:
        record the response with its tool calls marked as skipped
        stop with a context counting error

    if the response has no tool calls:
        save it as the final reply and end the turn
    if no model steps remain:
        save the response with its tool calls marked as skipped
        record that the step budget is exhausted and end the turn

    save the assistant response (tool calls and optional text)
    for each requested tool in order:
        check the run deadline
        dispatch the call through the tool registry
        append the result or tool error to the session history
```

The next preflight sees the entire tool batch in history. A large tool result can therefore trigger a pause after the tools have run. A compaction preview leaves the working history intact and ends the current turn. The run deadline also applies during preflight, generation, and tool execution. See [the runtime loop](src/harness/runtime.py#L145).

### Compaction design for session continuity

- The first version is scoped to continuing the active session. The [compaction prompts](src/harness/prompts/context_compaction_prompt.py) and [output schema](src/harness/memory/context_compaction.py) capture structured session state and source references. The runtime generates a preview after the pause, records it, and displays it in the UI. Replacing working context and resuming are still pending.
- The design compacts an older prefix and keeps a recent tail verbatim. Select the prefix at complete exchange boundaries so an assistant tool call stays with its result. Keep explicit user requirements distinguishable from inferences and validate source references.
- Measure the reassembled prompt before resuming. The summarizer has its own input and output budget, so a large prefix may need to be processed in chunks. Keep the original transcript for inspection and recovery.

See the [compaction learning guide](docs/context-compaction-learning-guide.md) for the design in depth and the [API documentation](docs/API_Documentation.md) for event and snapshot payloads.

From the repository root, run `uv run python scripts/demo_context_compaction.py`
to print a sample transcript, its structured summary, and the rendered
compaction message using local Ollama.
Use `--model` to select an installed model and `--input` to supply a JSON
array of messages.

`ContextCompactor.select_prefix()` takes a rendered-input budget and a token
counter for the summarizer. It tries cuts before user messages and backs up
until the rendered prompt fits. If the first turn pauses after a complete tool
batch, it can use that batch as a checkpoint. The returned index splits the
prefix from the verbatim tail. Zero means no prefix fits.
