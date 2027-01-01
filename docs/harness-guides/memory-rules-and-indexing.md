# Repo Rules, Persistent Memory & Codebase Indexing — Master Guide

> Single source of truth for **Hierarchical `AGENTS.md`/`CLAUDE.md` Rules, Cross-Session Memory & Fast Codebase Indexing** in `building-agent-harness`.

---

## Quick Status Overview

| Capability | Codebase Status | Primary Files |
| :--- | :--- | :--- |
| Memory Design Notes | Notes Only | `docs/agent-memory-learning-guide.md` |
| Hierarchical `AGENTS.md` / `CLAUDE.md` Loader | Pending | — |
| Cross-Session Persistent Memory (User/Project) | Pending | — |
| Repo Map / AST / LSP / CodeGraph Integration | Pending | — |

---

## 1. Core Mental Model

Skills are **task-specific playbooks** loaded on demand. Repo rules and memory solve two different problems:
1. **Repo Rules (`AGENTS.md` / `CLAUDE.md`):** Always-relevant project conventions (how to run tests, architecture invariants, forbidden patterns) scoped to the workspace or a subdirectory.
2. **Persistent Memory:** Cross-session facts & preferences learned over time (stored in app-data, outside git, bounded in tokens).
3. **Codebase Indexing (Repo Map / AST / LSP):** Giving the agent structural awareness (symbols, definitions, call graphs) in ~1–2k tokens so it doesn't waste 10 turns running `list_files` and `search_files`.

---

## 2. What Is Missing vs. Codex & Claude Code

1. **Hierarchical Instruction Discovery (`AGENTS.md` / `CLAUDE.md`):**
   - Loading `~/.codex/AGENTS.md` (or `~/.claude/CLAUDE.md`) → `<repo>/AGENTS.md` → subdirectory `AGENTS.md` when touching files in that subtree, with byte caps and clear precedence.
2. **Cross-Session Memory Store:**
   - Structured user/project memory in `<app-data>` with explicit read/write/forget controls and staleness pruning (never silently poisoning future sessions with outdated facts).
3. **Structural Code Intelligence:**
   - Tree-sitter repo map, LSP diagnostics/go-to-definition tool, or CodeGraph integration so the agent gets exact symbol locations and type errors immediately after edits.

---

## 3. Key Interview Questions

1. *"How do `SYSTEM_PROMPT`, `AGENTS.md`, `SKILL.md`, and cross-session memory differ in scope, lifetime, and injection timing?"*
2. *"Why is naive vector-RAG often worse than `ripgrep` + a tree-sitter repo map for coding agents?"*
3. *"What goes wrong when an agent writes unverified 'memories' to disk after a failed run?"*

---

## 4. Next Implementation Milestones

- [ ] Implement hierarchical `AGENTS.md` / `CLAUDE.md` loader with byte caps and workspace-relative path jailing.
- [ ] Add an explicit, inspectable memory store in `<app-data>/workspaces/<id>/memory.md` (or structured entries).
- [ ] Add a tree-sitter repo-map or LSP diagnostics tool for post-edit feedback.
