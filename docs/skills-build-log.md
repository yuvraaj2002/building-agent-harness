# Agent Skills & Skill Registry: Build Log & Production Roadmap

> Living engineering & study notes for `building-agent-harness` — covering first-principles foundations of the Agent Skills specification, what is currently implemented in the codebase, and the step-by-step roadmap to build a production-grade skill engine. Structured so each section doubles as source material for technical posts.

---

## Core Mental Model (From First Principles)

### 1. What Is a Skill (and How Does It Differ from Tools or Prompts)?
- **System Prompt:** Global rules that apply to *every* turn (identity, safety, core behavior). Must stay small because it is pinned on 100% of calls.
- **Tool:** An executable capability (`read_files`, `apply_patch`, `git_diff`) — *what* actions the agent can take in the world.
- **Skill:** A modular, reusable **procedural playbook** (`SKILL.md` + optional supporting files) — *how* to execute a specialized workflow deterministically without forcing the LLM to reinvent the procedure by trial and error.

### 2. Anatomy of a Skill (Agent Skills Specification)
A skill is a **directory** (not just a loose Markdown file) one level inside a `skills/` root:

```text
<skills-root>/
  <skill-name>/
    SKILL.md          # Required: YAML frontmatter + Markdown instructions
    scripts/          # Optional: deterministic helper scripts
    references/       # Optional: detailed docs, schemas, examples loaded only when needed
    assets/           # Optional: templates, boilerplate files
```

Inside `SKILL.md`:
1. **YAML Frontmatter (`--- ... ---`):**
   - `name` *(required)*: lowercase ASCII slug matching the parent `<skill-name>` folder.
   - `description` *(required)*: concise trigger & capability summary — tells both humans and the LLM *when* to activate this skill.
   - *Optional ecosystem extensions:* e.g., `disable-model-invocation`, `user-invocable`, `argument-hint`, `effort`, `hooks`.
2. **Markdown Body:** Step-by-step instructions, constraints, examples, and pointers to bundled `references/` or `scripts/`.

### 3. Multi-Scope & Multi-Ecosystem Discovery + Precedence
Developers already maintain skills across multiple agent ecosystems (`.agents`, `.claude`, `.codex`) and at two scopes (**Workspace** vs. **User Profile**). A production harness discovers all six locations in deterministic priority order (first match wins on name collision):

1. `<workspace>/.agents/skills/*/SKILL.md` *(Workspace — Agents standard)*
2. `<workspace>/.claude/skills/*/SKILL.md` *(Workspace — Claude)*
3. `<workspace>/.codex/skills/*/SKILL.md` *(Workspace — Codex)*
4. `~/.agents/skills/*/SKILL.md` *(User — Agents standard)*
5. `~/.claude/skills/*/SKILL.md` *(User — Claude)*
6. `~/.codex/skills/*/SKILL.md` *(User — Codex)*

**Why Workspace > User?** A repository can override a personal global skill (e.g., `deploy` or `run-tests`) with project-specific rules.

### 4. Three-Level Progressive Disclosure (Why Skills Connect Directly to Token Budgeting)
If a user has 30 skills installed (~8,000 chars each), injecting every `SKILL.md` into the system prompt would burn ~70,000 pinned tokens on *every single turn* — destroying our input budget before the user even says "hi".

Production harnesses solve this with **3-Level Progressive Disclosure**:
- **Level 1 — Metadata Catalog (Always Pinned, ~25–40 tokens/skill):** Inject *only* `name` + `description` into the system prompt so the model knows what skills exist.
- **Level 2 — Skill Body (Loaded On Demand):** Full `SKILL.md` instructions enter context *only* when explicitly selected by the user (`$skill-name`) or loaded autonomously by the model via a `load_skill(name)` tool.
- **Level 3 — Bundled Resources (Loaded On Demand):** Supporting files under `references/`, `scripts/`, or `assets/` are read *only* when the `SKILL.md` workflow actually needs them.

---

## Implemented So Far (Baseline Audited)

### 1. Multi-Scope, Multi-Ecosystem Discovery & Precedence (`SkillRegistry.discover_skills`)
- **What works today:**
  - Scans Workspace (`<workspace>`) then User (`Path.home()`) across `.agents/skills`, `.claude/skills`, and `.codex/skills`.
  - Uses `skills.setdefault(name, skill)` so higher-precedence scopes/sources win deterministically on duplicate names.
  - Enforces path containment (`is_relative_to`) so symlinks inside `skills/` cannot escape the workspace root or user home directory.
- **Code:** `src/harness/skills/registry.py`, `src/harness/skills/skills_config.py`

### 2. Spec Validation + Cross-Ecosystem Frontmatter Compatibility
- **What works today:**
  - Parses YAML frontmatter safely (`yaml.safe_load`) and validates standard fields against the official `skills_ref.validator.validate_metadata` validator.
  - Strips known Claude frontmatter extension keys (`CLAUDE_FRONTMATTER_FIELDS`: `disable-model-invocation`, `user-invocable`, `argument-hint`, `context`, `agent`, `model`, `hooks`, `effort`, `shell`) prior to strict spec validation so `.claude` and shared `.agents` skills load cleanly without false-positive schema errors.
  - Verifies `metadata["name"] == directory.name` and ASCII naming; logs and skips malformed skills during discovery without crashing the session.
- **Code:** `src/harness/skills/registry.py`

### 3. Bounded On-Demand Instruction Loading (`SkillRegistry.load_skill_instructions`)
- **What works today:**
  - Re-verifies regular-file status and symlink containment at load time (protecting against TOCTOU swaps between discovery and read).
  - Enforces `MAX_SKILL_BYTES = 50_000` so a runaway `SKILL.md` cannot blow up the prompt budget.
  - Strips YAML frontmatter and returns normalized Markdown instructions.
- **Code:** `src/harness/skills/registry.py`, `src/harness/skills/skills_config.py`

### 4. Explicit User `$` Skill Selection (UI + Turn-Scoped Injection)
- **What works today:**
  - `GET /skills?session_id=...` discovers and returns `{name, description, scope, source}` for the session's workspace + user profile.
  - UI `Composer.tsx` provides a `$` skill picker with search, scope filter (`all` / `user` / `workspace`), and source filter (`all` / `agents` / `claude` / `codex`), allowing up to 3 explicit skills per turn.
  - `runtime_factory.py` (`_load_selected_skills`) loads the chosen skills and `AgentRuntime._model_input()` injects them into the turn's system context as `User-selected skill (<name>) for this turn:\n<instructions>`.
- **Code:** `src/harness/api/routes/skills.py`, `src/harness/api/runtime_factory.py`, `src/harness/runtime.py`, `ui/src/components/Composer.tsx`

### 5. Configurable `skill_sources` + Explicit Precedence UI
- **Problem:** Some users want `.claude` and `.codex` skills alongside `.agents`, while others want only `.agents` skills without cross-ecosystem noise.
- **Solution:**
  - Exposed `skill_sources: list[SkillSource]` (default `["agents", "claude", "codex"]`, non-empty, canonicalized to `agents → claude → codex`) in `WorkspaceSettings` and `SessionSettings` (`settings.json` with workspace inheritance & override).
  - Updated `SkillRegistry.discover_skills(..., sources=...)`, `GET /skills`, and `build_runtime_for_session` to filter by the session's effective `skill_sources`.
  - Added a **Skill discovery** section in `WorkspaceSettingsPanel.tsx` with checkboxes for Agents (`.agents`), Claude (`.claude`), and Codex (`.codex`) plus the explicit precedence note: `Precedence: Workspace before User · Agents → Claude → Codex`.
- **Code:** `src/harness/settings/workspace.py`, `src/harness/settings/session.py`, `src/harness/skills/registry.py`, `src/harness/api/routes/skills.py`, `ui/src/api/types.ts`, `ui/src/components/WorkspaceSettingsPanel.tsx`

### 6. Levels 1, 2 & 3 Progressive Disclosure (`<available_skills>` + `load_skill` Tool + Activity UI)
- **Problem:** Without manual `$skill` tagging, the LLM had no awareness of available skills, couldn't load instructions on demand, and couldn't read bundled `references/` or `scripts/` inside user-profile skills (`~/.agents/skills/...`).
- **Solution:**
  - **Level 1:** `AgentRuntime._model_input()` injects `<available_skills>` (`name`, `scope`, `description`) for all model-invocable skills (excluding `disable-model-invocation: true`), and `_context_signature()` includes it so token budgeting stays exact.
  - **Level 2 & 3:** Added `load_skill(name, resource_path?)` tool (`src/harness/tools/load_skill.py`) backed by `SkillRegistry`:
    - `load_skill(name)` loads Markdown instructions + lists bundled files (`list_skill_resources`), and avoids duplicating the body if already loaded via `$skill` this turn.
    - `load_skill(name, resource_path)` reads bundled files (`load_skill_resource`) strictly jailed to `skill.path.parent` (`is_relative_to` + `MAX_SKILL_BYTES`), enabling user-scope skills to access their own `references/` and `scripts/` safely.
  - **UI:** `Conversation.tsx` renders `load_skill` calls inline as `Loaded skill <name>` or `Loaded resource <resource_path>`.
- **Code:** `src/harness/tools/load_skill.py`, `src/harness/skills/skills_config.py`, `src/harness/skills/registry.py`, `src/harness/runtime.py`, `src/harness/api/runtime_factory.py`, `ui/src/components/Conversation.tsx`

### 7. Skill Registry Caching & `mtime_ns` Invalidation (`SkillRegistry.discover_skills`)
- **Problem:** `SkillRegistry().discover_skills(...)` walked 6 directory trees and ran `yaml.safe_load` / `validate_metadata` on every `GET /skills` call and every turn start.
- **Solution:**
  - Added a thread-safe (`threading.Lock`) module-level cache shared across fresh `SkillRegistry()` instances, keyed by `(canonical_root, scope, source)` so changing `skill_sources` reuses cached per-source entries without duplicate cache keys or re-parses.
  - Builds a lightweight deterministic fingerprint per source directory (`exists`, `st_mtime_ns`, and sorted `(child_name, st_mtime_ns, st_size)` for direct child `SKILL.md` files), preserving the `is_relative_to(root)` symlink escape check before trusting or caching any directory.
  - Returns a fresh `dict` on every call so caller mutations cannot corrupt cached entries; exposes `SkillRegistry.clear_cache()` for tests.
- **Code:** `src/harness/skills/registry.py`, `tests/unit/test_skill_discovery.py`

---

## Yet To Implement (Production-Grade Roadmap)

### Priority 1 (Implemented): Skill Registry Caching & Mtime Invalidation
- Moved to **Implemented So Far (#7)** above.

### Priority 2: Per-Workspace / Session `disabled_skills` Policy
- **Why:** Teams may want to disable specific individual skills in a workspace or session (mirroring `disabled_tools`) without disabling an entire ecosystem source.
- **Planned Design:** Add `disabled_skills: list[str]` to `WorkspaceSettings` and `SessionSettings`, filtering them out of `GET /skills`, `<available_skills>`, and `load_skill`.
