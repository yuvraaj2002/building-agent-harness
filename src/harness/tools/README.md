# Harness tools and capability gaps

Inventory checked on 2026-12-22. This document records the current state and
possible additions; it does not commit us to implementing every capability.

## Available tools

`ToolRegistry.with_workspace_tools(workspace)` creates a registry with the tools
below. Without a workspace, the registry is empty. Git tools require `git_enabled=True`; editing requires
`allow_edits=True`. The API sets these flags based on workspace availability and
whether the workspace is a Git work tree.

| Tool | Purpose | Availability |
| --- | --- | --- |
| `list_files` | List a directory's files and subdirectories with pagination. | Workspace |
| `glob_files` | Find files by filename or relative-path glob. | Workspace |
| `read_files` | Read one file or batch up to ten files or line ranges in one call. | Workspace |
| `search_files` | Find matching text lines with ripgrep, with regex or literal matching and paginated results. | Workspace; requires `rg` on PATH |
| `git_status` | Inspect staged, unstaged, and untracked paths. | Git enabled |
| `git_diff` | Inspect staged or unstaged changes. | Git enabled |
| `git_log` | Browse commit history, optionally for a path. | Git enabled |
| `git_show` | Inspect a commit or a tracked file at a revision. | Git enabled |
| `apply_patch` | Create, update, or delete text files using a unified diff. | Edits enabled |

There are **9 registered tools** when Git and edits are enabled. `read_file`
remains an internal implementation and is not registered for the model. Resource budgets
and defaults are defined in the [`ToolLimits` class](tool_limits.py); the tool
schemas and handlers use those values.

## Reading and pagination audit

| Tool | Continuation and limits to verify |
| --- | --- |
| `read_files` | One item gets up to 50,000 content bytes; two or more items get up to 4,000 bytes per item. Each item can use inclusive line numbers or a byte offset, not both. Start byte paging with `byte_offset: 0`, then pass back `next_byte_offset` from that item's `content` until it is `null`. Use `max_bytes_per_file` of at least 4 to guarantee progress on UTF-8. Errors remain independent per file. |
| `list_files` | Pass `next_offset` back with the same directory and page size. The directory is sorted before returning a page. |
| `glob_files` | Pass `next_offset` back with the same query. A `scan_limited` result can omit later matches; narrow the directory to scan them. |
| `search_files` | Ripgrep searches eligible files without a per-file prefix cap. Directory searches respect ignore rules within the searched tree and skip hidden files, known generated directories, and symlinks. Use `glob` to narrow the query or `literal: true` to match plain text. Pass `next_offset` back with the same query; `incomplete: true` means a limit or search error prevented confirming the page or its end. |
| `git_status` | Capped change records and path bytes. Pass the opaque `next_offset` back as `offset` with the same path. Renames are counted as one change record. |
| `git_diff` | Returns text by default. Start structured paging with `byte_offset: 0`; use `next_byte_offset` for the next call with the same `path` and `staged` flag. |
| `git_log` | Returns `next_offset` from the number of commit records returned. A single oversized record still returns its commit ID and date, with a notice instead of the author and subject. |
| `git_show` | Returns text by default. Start with `byte_offset: 0` for structured pages of a commit diff or historical file. Use the returned `commit_id` as `revision` on later pages so a change to `HEAD` does not change the output. |
| `apply_patch` | Opt-in unified diffs, pre-publication validation, per-file size checks before and after applying the patch, and rollback on publication failure. The syntax is unified diff, not the Codex-native `*** Begin Patch` format. |

Offset-based pages are not snapshots. Keep the query and underlying files or Git
history unchanged between pages if you need gap-free results. When a Git tool
returns `truncated: true` without a continuation, the query reached a paging
limit; narrow the path where supported. Output limits also
aren't total work limits: later line ranges can scan a long prefix, and each search
page reruns ripgrep. Prefer narrow paths or globs for large trees. The harness
bounds the search subprocess with a deadline and returns bounded snippets; use
`read_files` when you need surrounding lines.

Install [ripgrep](https://github.com/BurntSushi/ripgrep#installation) before running
workspace searches or their tests (`brew install ripgrep` on macOS or
`sudo apt install ripgrep` on Debian/Ubuntu). Without it, `search_files` returns
`dependency_missing`.

Run the consolidated workspace-tool tests with:

```sh
uv run pytest tests/unit/test_workspace_tools.py
```

## Implemented but not exposed

| Tool | Current state | Remaining work |
| --- | --- | --- |
| `run_check` | Handler and schema exist in `run_check.py`, but the workspace registry does not register it. Runs named, host-configured commands with timeout and output limits. | Wire trusted check configuration into registry construction and expose the configured checks to the model. |

`run_check` is not a general shell. Its commands can execute workspace code with
the server user's privileges; the allowlist and reduced environment are not a
sandbox.

## Missing capabilities

These are capability gaps relative to mature coding harnesses such as Claude
Code and Codex. Exact tool names and availability vary by product and configuration.
Some capabilities can share an implementation rather than requiring separate tools.

| Capability | What it enables | Suggested priority |
| --- | --- | --- |
| Test/build execution | Run checks, inspect failures, and verify edits. `run_check` is a starting point. | First |
| General command execution | Run project scripts, install dependencies, and perform Git writes when authorized. | Next, with execution permissions and isolation designed alongside it |
| Process management | Start development servers, poll output, send input, and stop processes. | After command execution |
| Web search and fetch | Consult current documentation and retrieve external references. | Later |
| MCP client integration | Discover and call external tools such as GitHub or database connectors. | Later |
| Plan/task tracking tools | Maintain explicit progress across longer tasks. | As needed |
| Structured user questions | Collect choices or missing requirements during a run. | As needed |
| Subagent orchestration | Delegate independent tasks and collect their results. | After the single-agent workflow is reliable |
| Image inspection and browser interaction | Inspect screenshots and verify rendered UI behavior. | As UI verification becomes a goal |
| Language-server integration | Navigate definitions/references and retrieve diagnostics beyond text search. | As needed |

## Main gap

The agent can currently inspect and edit code, but cannot use the registered
tools to complete the **edit → run → observe → fix** loop. Exposing bounded
test/build execution is the first practical improvement. A larger tool count
alone does not establish capability parity.

Skills, session persistence, context compaction, and worktree management are
harness features rather than entries in this tool inventory. Execution isolation
and approval enforcement are runtime controls that must accompany broader execution.

## References

- Current registration: [`registry.py`](registry.py)
- API registry construction: [`runtime_factory.py`](../api/runtime_factory.py)
- Existing check executor: [`run_check.py`](run_check.py)
- [Claude Code tool reference](https://code.claude.com/docs/en/tools-reference)
- [Codex prompting guide and execution tools](https://developers.openai.com/cookbook/examples/gpt-5/codex_prompting_guide)
- [OpenAI Docs MCP setup for Codex](https://developers.openai.com/learn/docs-mcp)
