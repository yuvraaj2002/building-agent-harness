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

### From user message to final reply

The outer loop shows the conversation from the user's perspective. The app
saves each new user message and calls `AgentRuntime.advance()` for that turn.

```text
While the conversation continues:
    Receive a user message and add it to the session history.

    For this turn, repeat up to the limit on model calls:
        Read the current history, including any tool results already saved.

        If the app provided a context checker:
            Check the size of the prompt we are about to send.
            If it exceeds the configured threshold:
                Tell the user the turn paused.
                Generate a compaction preview if configured.
                End this turn.

        Send the history to the model and record its token usage.
        If the context checker ran and the model's token counts fail validation:
            Save the response, mark any requested tools as skipped, and stop.

        If the model asked for no tools:
            Save its reply as the final answer and end this turn.

        If we have used the last allowed model call:
            Save the response, mark its tool requests as skipped,
            tell the user the limit was reached, and end this turn.

        Save the model's tool requests and any text it returned.
        For each requested tool, in order:
            Check whether there is time left in the turn.
            Run the tool through the registry.
            Add its result or error to the history.

        Go back to the prompt check before the next model call.
```

A model call can request several tools. For example, if the first model call
requests two tools, both results are saved before the second model call.
That second call counts toward the limit on model calls. Each tool runs
inside the tool loop, using the same turn deadline.

The context checker is optional. When present, it can pause the turn before
the next model call if the tool results made the prompt too large. A compaction
preview leaves the working history intact and ends the current turn. The time
limit also applies while checking the prompt, calling the model, and running
tools. See [the runtime loop](src/harness/runtime.py#L145).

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
