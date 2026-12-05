---
name: log-harness-engineering
description: >
  Append a Building Agent Harness learning, decision, gotcha, experiment note, or
  status update to the fixed Notion page "Harness Engineering". Use when the user
  asks to log/note/save something to Notion for this project, mentions the Harness
  Engineering page, or runs /log-harness-engineering. Project-only; do not search
  Notion for the destination page.
---

# Log Harness Engineering learning

Capture a learning from this repo and append it to the fixed Notion project page.
Use only when the user explicitly asks to log, note, save, or add something for
Harness Engineering / this project.

## Fixed destination

Do **not** search Notion for the page.

Always use:

- Title: Harness Engineering
- URL: https://app.notion.com/p/42d6d344dcd6817ca0a5c9cde56594ad
- Page ID: `42d6d344-dcd6-817c-a0a5-c9cde56594ad`
- Parent: Work

## Required inputs

- Note content from the user (concept, decision, gotcha, experiment, milestone)
- Optional: milestone (`M0`, `M1`, …), kind, source (file, commit, PRD section)

If the user asks to log something but gives no content, ask once for the note text.

## Procedure

1. Fetch the destination page by the ID or URL above (Notion MCP `notion-fetch`).
2. Preserve all existing content. Never replace the whole page.
3. Append under `## Notes`. If missing, add that heading at the end, then append.
4. Write each entry as:

```markdown
### YYYY-MM-DD — short title

- **Milestone:** M0 (omit if unknown)
- **Kind:** learning | decision | gotcha | experiment | status

<body: 1–5 short bullets or a short paragraph; keep concrete>
```

5. Use today's date unless the user specifies another.
6. Keep entries concise unless the user pastes longer text to store as-is.
7. Do not invent learnings — only what the user provided or clearly confirmed.
8. Verify the update, then report the page URL and a one-line summary.

## Update rules

- Prefer scoped insert/update under Notes so intro, Status, and repo link stay intact.
- Change Status only when the user explicitly asks.
- Never delete prior Notes entries unless the user asks to remove a specific one.

## Failure handling

- If Notion tools are unavailable: say so and return the drafted note in chat.
- If fetch fails: retry once with the URL above; search only if both ID and URL fail.
- If unsure whether to write: ask before writing.

## Done when

- The Harness Engineering page has the new Notes entry
- Unrelated page content is unchanged
- The user gets the page URL and a short confirmation
