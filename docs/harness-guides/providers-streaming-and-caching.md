# Providers, Streaming & Prompt Caching — Master Guide

> Single source of truth for **Normalized Provider Adapters, Token/Thinking Streaming, Prompt Caching & Reliability Routing** in `building-agent-harness`.

---

## Quick Status Overview

| Capability | Codebase Status | Primary Files |
| :--- | :--- | :--- |
| Provider Registry & Credentials | Implemented | `src/harness/providers/registry.py`, `src/harness/providers/credentials.py` |
| Model Adapter & Metadata | Implemented | `src/harness/providers/model_adapter.py`, `src/harness/providers/model_metadata.py` |
| Provider Error Classification | Implemented | `src/harness/providers/errors.py` |
| Implementation & Adapter Notes | Implemented (Docs) | `docs/model-provider-implementation-plan.md`, `docs/provider-adapter-notes.md` |
| Explicit Prompt-Cache Breakpoints (`cache_control`) | Pending / Partial | — |
| Retry/Backoff & Fallback Model Routing | Pending / Partial | — |
| Reasoning / Thinking Effort & Encrypted State Handling | Pending / Partial | — |

---

## 1. Core Mental Model

A harness's core value is keeping the **LLM interchangeable** while extracting maximum speed, cost efficiency, and reliability from each provider:
- **Normalized Interface:** The runtime speaks one internal event/message/tool-call schema; adapters translate to/from OpenAI Responses/Chat, Anthropic Messages, Gemini, DeepSeek, or OpenRouter.
- **Prompt Cache Engineering:** Prefix KV caching cuts input cost by 75–90% and slashes TTFT—but *only* if system prompt, sorted tool schemas, and `<available_skills>` stay byte-identical across turns.

---

## 2. What Is Implemented Today

- **Provider Registry & Credentials (`src/harness/providers/`):** Manages provider keys, model metadata (context limits, output budgets), and HTTP response fixture testing.
- **Normalized Adapter (`model_adapter.py`, `errors.py`):** Abstracts provider calls and classifies provider errors cleanly.

---

## 3. What Is Missing vs. Codex & Claude Code

1. **Provider-Specific Prompt Cache Breakpoints:**
   - Placing explicit `cache_control` markers (Anthropic) / `prompt_cache_key` (OpenAI) at stable boundaries (system + tools + stable prefix) and tracking `cached_tokens` in usage telemetry.
2. **Resilient Retries & Rate-Limit Handling:**
   - Exponential backoff with jitter on `429` / `5xx` / transient stream drops, honoring `Retry-After` headers, and optional fallback routing.
3. **Reasoning / Thinking Token Normalization:**
   - Cleanly streaming reasoning summaries, preserving provider-required thinking blocks/signatures across multi-turn tool calls, and exposing `reasoning_effort` per session/run.

---

## 4. Key Interview Questions

1. *"What single mistake in tool registration or dynamic timestamps silently destroys 90% of your prompt cache hit rate?"*
2. *"Why do multi-turn tool calls with reasoning models (e.g., Anthropic extended thinking or OpenAI reasoning items) fail if you only persist plain text?"*

---

## 5. Next Implementation Milestones

- [ ] Add `cached_tokens` / cache-hit-rate tracking to `TokenUsage` and session telemetry.
- [ ] Add explicit cache-breakpoint placement in provider adapters where supported.
- [ ] Add jittered retry/backoff middleware for transient `429`/`5xx` stream failures.
