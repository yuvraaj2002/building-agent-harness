# MCP & External Extensibility — Master Guide

> Single source of truth for **Model Context Protocol (MCP) Client, Deferred Tool Loading & Lifecycle Hooks** in `building-agent-harness`.

---

## Quick Status Overview

| Capability | Codebase Status | Primary Files |
| :--- | :--- | :--- |
| Internal Tool Registry & Approvals | Implemented | `src/harness/tools/registry.py`, `src/harness/tools/approvals.py` |
| MCP Client (stdio & Streamable HTTP/SSE) | Pending | — |
| Deferred / Lazy MCP Tool Discovery (`tool_search`) | Pending | — |
| Lifecycle Hooks (`PreToolUse`, `PostToolUse`, `Stop`) | Pending | — |

---

## 1. Core Mental Model

Hardcoding every integration (GitHub, Linear, Postgres, browser automation) into the harness doesn't scale. **MCP** standardizes external tool/resource discovery, while **hooks** let users attach deterministic local checks (formatters, policy gates, notifications) to harness lifecycle events without forking the runtime.

---

## 2. What Is Missing vs. Codex & Claude Code

1. **MCP Client & Server Lifecycle:**
   - Spawning local `stdio` MCP servers and connecting to remote Streamable HTTP/SSE servers, handling timeouts, crashes, and clean shutdown.
2. **Deferred Tool Loading (Context Budget Protection):**
   - Connecting 5 MCP servers can add 80+ tool schemas (~20k+ tokens) to every prompt. Like Claude Code's `ToolSearch`, keep external MCP schemas **deferred** until the model searches/loads them.
3. **Security & Trust Boundaries for MCP:**
   - Namespacing (`mcp__<server>__<tool>`) to prevent collisions with built-in tools, routing all external MCP calls through `ToolApprovalPolicy`, and treating MCP tool outputs as untrusted data.
4. **Lifecycle Hooks:**
   - Deterministic hooks on `PreToolUse` (block/modify), `PostToolUse` (e.g., auto-run `ruff` after `apply_patch`), and `Stop` (verify tests pass before finishing).

---

## 3. Key Interview Questions

1. *"If a user connects 6 MCP servers with 100 tools total, what happens to your prompt cache, token cost, and tool-selection accuracy—and how do you fix it?"*
2. *"Why must MCP tools be namespaced and treated differently from built-in tools in `ToolApprovalPolicy`?"*

---

## 4. Next Implementation Milestones

- [ ] Add MCP server config in workspace/user settings and a `MCPManager` for `stdio` + HTTP transports.
- [ ] Add deferred MCP schema loading (`tool_search`) so unused MCP tools cost zero schema tokens.
- [ ] Add `PreToolUse` / `PostToolUse` / `Stop` hook execution with bounded timeouts.
