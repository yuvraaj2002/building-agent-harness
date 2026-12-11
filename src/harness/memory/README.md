# Model context management

`context_config.py` defines a 32768-token window, 4096-token generation cap
and an 80% preflight input threshold. API runtimes
preflight each model call using Ollama's exact rendered prompt and a pinned
model tokenizer. The active allocation is verified and smaller windows are
respected. Compatibility is validated only for the current Liquid GGUF digest;
unsupported models, missing counts or count discrepancies stop execution.

`context_updated` snapshots are persisted separately from cumulative token usage.
`compaction_required` pauses when the rendered input exceeds 80% of the effective
window (26,215 input tokens at 32K capacity). Output usage is recorded after
generation. These events pass through the [session event handler](../session_events/README.md).
No summarizer or history deletion is implemented. See the context section of
`docs/API_Documentation.md` for payloads and live verification evidence.
