---
name: log-harness-engineering
description: >
  Update the Building Agent Harness Notion study notes on the fixed page
  "Harness Engineering". Use when the user asks to log/note/save something to
  Notion for this project, mentions the Harness Engineering page, or runs
  /log-harness-engineering. Project-only; do not search Notion for the destination.
---

# Update Harness Engineering study notes

Keep the fixed Notion page as continuous **student notes** (textbook-style sections),
not a dated changelog.

## Fixed destination

Do **not** search Notion for the page.

Always use:

- Title: Harness Engineering
- URL: https://app.notion.com/p/42d6d344dcd6817ca0a5c9cde56594ad
- Page ID: `42d6d344-dcd6-817c-a0a5-c9cde56594ad`
- Parent: Work

## Style

- No `### YYYY-MM-DD — …` headings
- No Milestone / Kind metadata lines
- Use numbered or named sections (`## 1. …`, `## Topic`)
- Merge new material into the right existing section when possible
- Prefer clear revision notes a student can reread later

## Procedure

1. Fetch the destination page by the ID or URL above.
2. Preserve the page purpose; never wipe unrelated structure without need.
3. Integrate the new learning into the study-notes body (update section, or add a new section in order).
4. Update **Where I am** only when progress actually changed or the user asks.
5. Do not invent learnings — only what the user provided or clearly confirmed.
6. Report the page URL and a one-line summary of what changed.

## Failure handling

- If Notion tools are unavailable: say so and return the drafted notes in chat.
- If fetch fails: retry once with the URL above; search only if both ID and URL fail.
- If unsure where a note belongs: ask before writing.

## Done when

- The page still reads as continuous student notes
- New material is in the right section (not a dated log entry)
- The user gets the page URL and a short confirmation
