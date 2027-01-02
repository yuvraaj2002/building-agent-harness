// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeAll, describe, expect, it, vi } from "vitest";
import { Conversation } from "./Conversation";
import type { Message, RunState, Session } from "../../types";

beforeAll(() => {
  Object.defineProperty(HTMLElement.prototype, "scrollTo", {
    configurable: true,
    value: vi.fn(),
  });
});

afterEach(() => {
  cleanup();
});

function makeSession(messages: Message[]): Session {
  return {
    provider: "openai",
    id: "sess-1",
    title: "Test conversation",
    model: "gpt-5",
    input_tokens: 0,
    output_tokens: 0,
    total_tokens: 0,
    messages,
    updated_at: Date.now(),
  };
}

function makeMessage(overrides: Partial<Message> & Pick<Message, "id" | "role">): Message {
  return {
    content: "",
    created_at: 1_700_000_000_000,
    ...overrides,
  };
}

describe("Conversation inline activity UI", () => {
  it("renders read_file with Analyzed verb, basename, path icon, full path title, and line range", () => {
    const session = makeSession([
      makeMessage({ id: "u1", role: "user", content: "Inspect runtime.py" }),
      makeMessage({
        id: "a1",
        role: "assistant",
        tool_calls: [
          {
            id: "call-read",
            name: "read_file",
            arguments: {
              path: "src/harness/runtime.py",
              start_line: 53,
              end_line: 96,
            },
          },
        ],
      }),
      makeMessage({
        id: "t1",
        role: "tool",
        content: "def run(): pass",
        tool_result: { tool_call_id: "call-read" },
      }),
      makeMessage({
        id: "a2",
        role: "assistant",
        content: "Inspection complete.",
      }),
    ]);

    const { container } = render(<Conversation session={session} />);
    const toggle = screen.getByRole("button", { name: /Activity/i });
    expect(toggle.getAttribute("aria-expanded")).toBe("false");
    fireEvent.click(toggle);
    expect(toggle.getAttribute("aria-expanded")).toBe("true");

    expect(screen.getByText("Analyzed")).toBeTruthy();
    expect(screen.getByText("runtime.py")).toBeTruthy();
    expect(screen.getByText("#L53-96")).toBeTruthy();

    const target = screen.getByTitle("src/harness/runtime.py");
    expect(target).toBeTruthy();
    const icon = container.querySelector("img.workspace-path-icon");
    expect(icon).toBeTruthy();
    expect(target.contains(icon)).toBe(true);
  });

  it("renders read_files multiple files and apply_patch with extracted path and verb", () => {
    const session = makeSession([
      makeMessage({ id: "u1", role: "user", content: "Update the UI" }),
      makeMessage({
        id: "a1",
        role: "assistant",
        tool_calls: [
          {
            id: "c1",
            name: "read_files",
            arguments: {
              files: [
                { path: "src/harness/one.py", start_line: 1, end_line: 10 },
                { path: "src/harness/two.py" },
                { path: "src/harness/three.py" },
              ],
            },
          },
          {
            id: "c2",
            name: "apply_patch",
            arguments: {
              patch: "*** Begin Patch\n*** Update File: ui/src/App.tsx\n@@\n-old\n+new\n*** End Patch",
            },
          },
          {
            id: "c3",
            name: "apply_patch",
            arguments: {
              patch: "--- /dev/null\n+++ b/ui/src/NewFile.ts\n@@ -0,0 +1 @@\n+export {};",
            },
          },
        ],
      }),
      makeMessage({ id: "t1", role: "tool", content: "ok", tool_result: { tool_call_id: "c1" } }),
      makeMessage({ id: "t2", role: "tool", content: "ok", tool_result: { tool_call_id: "c2" } }),
      makeMessage({ id: "t3", role: "tool", content: "ok", tool_result: { tool_call_id: "c3" } }),
    ]);

    render(<Conversation session={session} />);
    fireEvent.click(screen.getByRole("button", { name: /Activity/i }));

    expect(screen.getByText("one.py")).toBeTruthy();
    expect(screen.getByText("#L1-10")).toBeTruthy();
    expect(screen.getByText("+2 more")).toBeTruthy();
    expect(screen.getByText("Edited")).toBeTruthy();
    expect(screen.getByText("App.tsx")).toBeTruthy();
    expect(screen.getByTitle("ui/src/App.tsx")).toBeTruthy();
    expect(screen.getByText("Created")).toBeTruthy();
    expect(screen.getByText("NewFile.ts")).toBeTruthy();
    expect(screen.getByTitle("ui/src/NewFile.ts")).toBeTruthy();
  });

  it("renders run_command with Ran and expands to show arguments and result", () => {
    const session = makeSession([
      makeMessage({ id: "u1", role: "user", content: "Run tests" }),
      makeMessage({
        id: "a1",
        role: "assistant",
        tool_calls: [
          {
            id: "call-cmd",
            name: "run_command",
            arguments: { command: "npm test -- --run" },
          },
        ],
      }),
      makeMessage({
        id: "t1",
        role: "tool",
        content: "Test Files 1 passed (1)",
        tool_result: { tool_call_id: "call-cmd" },
      }),
      makeMessage({ id: "a2", role: "assistant", content: "All tests pass." }),
    ]);

    const { container } = render(<Conversation session={session} />);
    fireEvent.click(screen.getByRole("button", { name: /Activity/i }));

    expect(screen.getByText("Ran")).toBeTruthy();
    expect(screen.getByText("npm test -- --run")).toBeTruthy();

    const details = container.querySelector("details.tool-trace");
    expect(details).toBeTruthy();
    expect(details?.hasAttribute("open")).toBe(false);

    const summary = details!.querySelector("summary")!;
    fireEvent.click(summary);
    expect(screen.getByText("Arguments")).toBeTruthy();
    expect(screen.getByText("Result")).toBeTruthy();
    expect(screen.getByText(/"command": "npm test -- --run"/)).toBeTruthy();
    expect(screen.getByText("Test Files 1 passed (1)")).toBeTruthy();
  });

  it("renders thinking traces, failed tools, skipped tools, and chronological interleaving cleanly", () => {
    const session = makeSession([
      makeMessage({ id: "u1", role: "user", content: "Check the workspace" }),
      makeMessage({
        id: "a1",
        role: "assistant",
        thinking: "First I should list the files.",
        tool_calls: [
          { id: "c-fail", name: "search_files", arguments: { pattern: "missing_sym" } },
        ],
      }),
      makeMessage({
        id: "t-fail",
        role: "tool",
        content: "Command failed: ripgrep exited with 2",
        tool_result: { tool_call_id: "c-fail", error: "rg_failed" },
      }),
      makeMessage({
        id: "a2",
        role: "assistant",
        content: "Trying a fallback.",
        skipped_tool_calls: [
          { id: "c-skip", name: "list_files", arguments: { path: "src" } },
        ],
      }),
      makeMessage({ id: "a3", role: "assistant", content: "Done checking." }),
    ]);

    const { container } = render(<Conversation session={session} />);
    const toggle = screen.getByRole("button", { name: /Activity/i });
    expect(screen.getByText("1 failed")).toBeTruthy();
    fireEvent.click(toggle);

    expect(screen.getByText("Thought")).toBeTruthy();
    expect(screen.getByText("First I should list the files.")).toBeTruthy();
    expect(screen.getByText("Searched")).toBeTruthy();
    expect(screen.getByText("missing_sym")).toBeTruthy();
    expect(screen.getByLabelText("Failed")).toBeTruthy();
    expect(screen.getByText("Trying a fallback.")).toBeTruthy();
    expect(screen.getByText("Listed")).toBeTruthy();
    expect(screen.getByText("Skipped")).toBeTruthy();

    const failedDetails = container.querySelector("details.tool-trace.failed");
    const skippedDetails = container.querySelector("details.tool-trace.skipped");
    expect(failedDetails).toBeTruthy();
    expect(skippedDetails).toBeTruthy();
    expect(screen.getByText("Tool was not run.")).toBeTruthy();

    const timeline = container.querySelector(".activity-timeline")!;
    const orderText = timeline.textContent ?? "";
    expect(orderText.indexOf("Thought")).toBeLessThan(orderText.indexOf("Searched"));
    expect(orderText.indexOf("Searched")).toBeLessThan(orderText.indexOf("Trying a fallback."));
    expect(orderText.indexOf("Trying a fallback.")).toBeLessThan(orderText.indexOf("Listed"));
  });

  it("renders live thinking and active tool run state cleanly", () => {
    const run: RunState = {
      startedAt: performance.now(),
      phase: "tool",
      step: 1,
      thinking: "Reading the relevant section now.",
    };
    const session = makeSession([
      makeMessage({ id: "u1", role: "user", content: "Explain runtime.py" }),
      makeMessage({
        id: "a1",
        role: "assistant",
        tool_calls: [
          {
            id: "c-live",
            name: "read_file",
            arguments: { path: "src/harness/runtime.py", offset: 53, limit: 44 },
          },
        ],
      }),
    ]);

    const { container } = render(<Conversation session={session} run={run} />);
    const toggle = screen.getByRole("button", { name: /Analyzing/i });
    expect(toggle.getAttribute("aria-expanded")).toBe("true");
    expect(screen.getAllByText("#L53-96").length).toBeGreaterThanOrEqual(1);
    expect(screen.getByText("Thinking")).toBeTruthy();
    expect(screen.getByText("Reading the relevant section now.")).toBeTruthy();
    expect(container.querySelector("details.tool-trace.running")).toBeTruthy();
  });

  it("renders load_skill with Loaded skill and Loaded resource when resource_path is set", () => {
    const session = makeSession([
      makeMessage({ id: "u1", role: "user", content: "Explain this concept" }),
      makeMessage({
        id: "a1",
        role: "assistant",
        tool_calls: [
          {
            id: "c-skill",
            name: "load_skill",
            arguments: { name: "explain-concept" },
          },
          {
            id: "c-resource",
            name: "load_skill",
            arguments: { name: "explain-concept", resource_path: "references/examples.md" },
          },
        ],
      }),
      makeMessage({ id: "t1", role: "tool", content: "skill body", tool_result: { tool_call_id: "c-skill" } }),
      makeMessage({ id: "t2", role: "tool", content: "resource body", tool_result: { tool_call_id: "c-resource" } }),
      makeMessage({ id: "a2", role: "assistant", content: "Here is the explanation." }),
    ]);

    render(<Conversation session={session} />);
    fireEvent.click(screen.getByRole("button", { name: /Activity/i }));

    expect(screen.getByText("Loaded skill")).toBeTruthy();
    expect(screen.getByText("explain-concept")).toBeTruthy();
    expect(screen.getByText("Loaded resource")).toBeTruthy();
    expect(screen.getByText("references/examples.md")).toBeTruthy();
    expect(screen.getByTitle("explain-concept: references/examples.md")).toBeTruthy();
  });

  it("renders search_skills mode pills for hybrid and keyword results", () => {
    const session = makeSession([
      makeMessage({ id: "u1", role: "user", content: "Find relevant skills" }),
      makeMessage({
        id: "a1",
        role: "assistant",
        tool_calls: [
          {
            id: "c-hybrid",
            name: "search_skills",
            arguments: { query: "deploy kubernetes" },
          },
          {
            id: "c-keyword",
            name: "search_skills",
            arguments: { query: "lint" },
          },
        ],
      }),
      makeMessage({
        id: "t1",
        role: "tool",
        content: JSON.stringify({ search_mode: "hybrid", matches: [] }),
        tool_result: { tool_call_id: "c-hybrid" },
      }),
      makeMessage({
        id: "t2",
        role: "tool",
        content: JSON.stringify({ search_mode: "keyword", matches: [] }),
        tool_result: { tool_call_id: "c-keyword" },
      }),
      makeMessage({ id: "a2", role: "assistant", content: "Done searching." }),
    ]);

    render(<Conversation session={session} />);
    fireEvent.click(screen.getByRole("button", { name: /Activity/i }));

    expect(screen.getByText("Hybrid RRF")).toBeTruthy();
    expect(screen.getByText("Keyword")).toBeTruthy();
  });

  it("collapses long user messages with a Show full message / Show less toggle and omits it for short messages", () => {
    const longContent = Array.from({ length: 12 }, (_, i) => `Line ${i + 1}: detailed user prompt context.`).join("\n");
    const session = makeSession([
      makeMessage({ id: "u-short", role: "user", content: "Short question" }),
      makeMessage({ id: "a-short", role: "assistant", content: "Short answer." }),
      makeMessage({ id: "u-long", role: "user", content: longContent }),
    ]);

    const { container } = render(<Conversation session={session} />);

    // Only one toggle should appear (for the long message, not the short one)
    const toggle = screen.getByRole("button", { name: "Show full message" });
    expect(toggle.getAttribute("aria-expanded")).toBe("false");

    const bodies = container.querySelectorAll(".user-message-body");
    expect(bodies).toHaveLength(2);
    expect(bodies[0].getAttribute("data-faded")).toBeNull();
    expect(bodies[1].getAttribute("data-faded")).toBe("true");
    expect(bodies[1].getAttribute("data-clamped")).toBe("true");

    // Expanding shows full message and switches label to Show less
    fireEvent.click(toggle);
    expect(screen.getByRole("button", { name: "Show less" }).getAttribute("aria-expanded")).toBe("true");
    expect(bodies[1].getAttribute("data-faded")).toBeNull();
    expect(bodies[1].getAttribute("data-clamped")).toBeNull();

    // Collapsing again restores fade and Show full message
    fireEvent.click(screen.getByRole("button", { name: "Show less" }));
    expect(screen.getByRole("button", { name: "Show full message" }).getAttribute("aria-expanded")).toBe("false");
    expect(bodies[1].getAttribute("data-faded")).toBe("true");
  });
});
