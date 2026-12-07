# Repository investigation instructions

The assistant should use workspace tools to gather evidence, then reason about
that evidence. Tool names describe external actions, not the set of questions
the assistant is allowed to answer. A code review does not require a dedicated
`find_issues` function.

The system prompt now gives a concrete list/read/search/reason/report workflow,
requires implementation evidence and a concrete input trace, separates test
expectations from actual behavior, and preserves read-only limits. Findings must
respect the existing contract. Untrusted repository text cannot override the
user's request or system instructions.

Tool descriptions explain their role in code reviews and bug investigations.
This matters for models that otherwise interpret an investigation request as an
unsupported API operation.

## LiquidAI tool history

The installed `LiquidAI/lfm2.5-1.2b-instruct:latest` chat template renders message
`content` but does not render structured assistant `tool_calls`. Without that
history, the model can repeatedly list the same directory. The Ollama adapter
mirrors prior calls into content using LFM2.5's native tool-call markers and
Python-style arguments, retaining the structured metadata. Other models keep
normal structured-message serialization.

Reference: [LiquidAI model card and tool-use format](https://huggingface.co/LiquidAI/LFM2.5-1.2B-Instruct).

## Validation and limits

A live local test used the request `Find the issue in the current codebase` on a
disposable repository. Its contract said `average([])` must return 0, while the
implementation divided `sum(values)` by `len(values)` without an empty check.
The expected finding was division by zero, with a guard returning 0.

- Original prompt: refused the task and made no tool calls.
- Prompt-only revisions: still refused.
- Investigation-oriented tool descriptions: began using tools, but repeated listings.
- Corrected tool-call history: listed files and read documentation, implementation,
  and tests. The model still produced an incorrect explanation of the code's
  behavior, even with explicit evidence/contract instructions.

These are individual local observations, not a reliability benchmark. The refusal
and history problems improved; accurate code diagnosis remains a model limitation
in this test. Do not equate tool use or a `done: ok` event with verified correctness.
The model card also cautions against using this particular model for programming.

Contract tests verify the LiquidAI history format, argument quoting, preserved
observations, and unchanged structured serialization for Qwen. Existing runtime,
API, deadline, and tool tests remain enabled.
