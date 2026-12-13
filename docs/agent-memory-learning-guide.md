# Engineering memory for an AI agent

Build **same-session continuity** first. Keep recent exchanges intact, summarize older exchanges when the prompt gets too large, and make the original evidence retrievable. Add **cross-session recall** once that path works and you can measure what retrieval improves.

## 1. Decide what the agent needs to remember

| Layer | Question it answers | What to keep | When it goes into the prompt |
| --- | --- | --- | --- |
| Recent turns | What just happened? | Verbatim user and assistant messages with their tool calls and results | On each call, within a token budget |
| Compacted session history | Where did we leave off? | The current objective, constraints, decisions, completed work, open questions, and pointers to evidence | When resuming a session whose older turns have been compacted |
| Durable memory | What from another session matters now? | Explicit preferences, project decisions, and useful records of past work | Only when relevant to the current task |

These layers describe **how the harness supplies context**. Semantic memory describes facts or preferences. Episodic memory describes past events or experiences. Procedural memory captures reusable ways of working. A compacted session summary can contain facts and episodes. A user-approved workflow may belong in a skill, where its instructions and activation are explicit. [LangChain memory overview](https://docs.langchain.com/oss/python/concepts/memory)

A conversation log can outlive a session without becoming part of every future prompt. The context window is the space the model has for this call's rendered input and generated output. In the models and tasks tested in *Lost in the Middle*, information placement affected recall even when the input fit. A larger window alone gives you little control over which evidence the model uses. [Lost in the Middle](https://aclanthology.org/2024.tacl-1.9/)

## 2. Start from the current harness

| Existing component | Where to look | How it fits |
| --- | --- | --- |
| SQLite session history and JSONL session events | [Session store](../src/harness/api/store.py) · [Transcript](../src/harness/session_events/transcript.py) | SQLite supplies the active messages. JSONL records session events. Prompt assembly can use the active messages without introducing transcript replay. |
| Runtime and model adapter | [Agent runtime](../src/harness/runtime.py) · [Ollama adapter](../src/harness/providers/ollama_model.py) | The runtime assembles history and adds the selected skill for this turn. Ollama renders the request with tool definitions. Preflight counts that rendered prompt before each model call, including after tool results. |
| Compaction preview | [Context compactor](../src/harness/memory/context_compaction.py) · [Runtime factory](../src/harness/api/runtime_factory.py) | The runtime can pause and generate a structured preview. Applying the summary to future prompts and continuing the same session is the first implementation milestone. |

Use the [current context configuration](../src/harness/memory/context_config.py) and the active Ollama allocation for live settings. The [compaction guide](context-compaction-learning-guide.md) is the deeper companion for session compaction and includes historical settings.

## 3. Milestone A — keep the same session usable

**First exercise.** Capture the rendered input size before a model call, then run a turn that includes a large tool result and capture it again. Identify which messages made the second prompt larger. This is the workload your compaction needs to handle.

1. **Assemble the working prompt.** Use the system prompt and selected skill, the active session summary if present, and the uncovered messages in chronological order. Include the latest user message once. Let the existing adapter render the prompt with the tool schemas and count it using preflight. A fixed last-N policy can help choose candidates, but the rendered token count decides what fits.
2. **Choose what to compact.** Reuse the compactor's complete-prefix selection. Keep the current user turn and avoid splitting an assistant's tool-call batch from its tool results. Budget the summarization call too. If an earlier summary exists, combine it with newly covered turns or regenerate from the original history where it fits. Track the actual transcript position covered, since the compactor's supplied slice can have local indices.
3. **Persist a checkpoint.** Store the validated summary and its coverage together in SQLite. A minimal record is a session ID, history generation or equivalent reset marker, last covered position, summary schema version, and summary contents. Apply it only against the history it was built from. Keep the original messages available for exact lookup. On restart, reconstruct the same summary plus uncovered tail. Clearing or deleting a session should invalidate its checkpoint.
4. **Check the rebuilt prompt before continuing.** Start with applying the checkpoint on the next model request. Keep a failed or oversized summary from replacing the previous checkpoint. If the current turn alone is too large, bound the tool output, keep a pointer to the original where available, or pause with a clear reason. Add automatic continuation after testing the pause and retry path. Resume from the next pending step so a completed tool action is executed only once.

An input budgeting rule to evaluate is `rendered input + output allowance + headroom <= effective window`. Set the compaction trigger early enough to leave space for an ordinary next step. The effective window comes from the active provider allocation. Count the final rendered request, since message formatting, tool schemas, and skill instructions all contribute. This is a proposed design constraint for the milestone. [Anthropic on context engineering](https://www.anthropic.com/research/effective-context-engineering-for-ai-agents) · [Current preflight implementation](../src/harness/memory/context_management.py)

### Recovering an exact older result

Suppose the compacted summary says “the migration check failed,” and the next user asks for the exact error. The summary should carry a source pointer, such as a session ID and message position or transcript event ID. Resolve the pointer against the original record and inject a bounded excerpt into the next call. If the original record is unavailable, say so. A summary is useful for maintaining direction, while the source record is what lets you quote accurately.

**Done when** a session can restart with the same summary and uncovered tail, retain every active tool call and result together, and recover an older exact error after compaction. Exercise summary failure and an oversized turn. Both should leave the history recoverable.

## 4. Milestone B — add explicit durable memory

Start with an explicit save action or a user request such as “Remember that this project uses `uv`.” Store a small SQLite record with scope, a stable key for things that can change, a value or short event description, a source pointer, and creation or update time. Start with project scope for repo-specific facts. Choose the scope in application code and apply it to every read, search, and write.

- **Write.** Accept confirmed facts, preferences, and decisions. Preserve where they came from. Temporary task details belong in the session. An assistant inference or text returned by a tool needs confirmation before it becomes durable user memory.
- **Update and delete.** A later correction supersedes the current value for the same key. When historical recall matters, keep a timestamped history until deletion. Make active entries inspectable, editable, and deletable. Keep saved memories and any search index consistent when deleting or replacing an entry.
- **Read.** Start with keyed lookup for known fields. For free-text recall, try SQLite FTS5 and BM25 if the local build provides it. Retrieve a few scoped candidates, enforce a token budget, and allow an empty result. Insert recalled entries as labeled reference data. System rules and tool permissions come from the harness. [SQLite FTS5 documentation](https://www.sqlite.org/fts5.html)
- **Improve from failures.** Add synonym handling or embeddings if relevant entries repeatedly fail to match paraphrased queries. Consider automatic extraction only after you can measure what it saves incorrectly, misses, or keeps after correction. The storage, retrieval, and answer stages each need separate checks. [LongMemEval paper](https://proceedings.iclr.cc/paper_files/paper/2025/file/d813d324dbf0598bbdc9c8e79740ed01-Paper-Conference.pdf)

**Done when** a preference saved in session A is recalled for a related request in session B, ignored on an unrelated task, scoped to the right project, corrected when updated, and omitted after deletion.

## 5. Evaluate memory where it can fail

Build a small set of deterministic transcripts around this harness. First compare full-history prompts on cases that fit, a recency-only baseline, and recent turns plus a summary. Add durable retrieval to the comparison when milestone B lands. Record input tokens, time spent compacting and retrieving, and whether the model completed the task. Use source IDs and assertions to test what was assembled before judging the generated answer.

| Case | What should happen |
| --- | --- |
| The current task depends on the latest tool result | The assembled prompt includes the call and result together. |
| An exact error exists only in compacted history | The harness can retrieve the source excerpt. The answer quotes the recorded text. |
| A preference changes between sessions | The current question uses the latest applicable value. A historical question can find the earlier value if it was retained. |
| A fact was never stored, or belongs to another project | Retrieval returns no applicable evidence. The answer acknowledges the gap. |
| A compaction attempt fails or races a reset | The previous checkpoint or reset state remains valid. Retrying does not repeat a completed tool action. |
| A memory is deleted | Subsequent retrieval omits it, including via the search index. |

LongMemEval covers extraction, reasoning across sessions, time, updates, and unanswered questions. Use those categories to expand your cases. For a coding agent, also test exact tool evidence and successful task continuation, since conversational recall alone cannot tell you whether the harness resumes work correctly. [LongMemEval paper](https://proceedings.iclr.cc/paper_files/paper/2025/file/d813d324dbf0598bbdc9c8e79740ed01-Paper-Conference.pdf)

### Questions to answer before implementing

1. Which part of the current turn do you need verbatim, and which part can be replaced by a reference to the original?
2. When a summary loses a test failure, how will you tell whether the compactor skipped it, retrieval missed it, or the model ignored evidence it received?
3. What should clearing a chat do to its summary, and what should happen to a preference the user explicitly saved for the project?
