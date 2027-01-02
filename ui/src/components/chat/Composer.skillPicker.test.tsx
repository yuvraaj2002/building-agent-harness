// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { createRef } from "react";
import { Composer } from "./Composer";
import { listSkills } from "../../api/client";

vi.mock("../../api/client", async () => {
  const actual = await vi.importActual<typeof import("../../api/client")>("../../api/client");
  return {
    ...actual,
    listSkills: vi.fn(),
    searchWorkspacePaths: vi.fn().mockResolvedValue([]),
  };
});

afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

describe("Composer skill picker", () => {
  it("shows only skills returned by the session API and hides redundant source filter when only one source is enabled", async () => {
    vi.mocked(listSkills).mockResolvedValue([
      {
        name: "claude-review",
        description: "Review changes using Claude conventions.",
        scope: "workspace",
        source: "claude",
      },
    ]);

    const inputRef = createRef<HTMLDivElement>();
    render(
      <Composer
        sessionId="sess-1"
        draft="$"
        setDraft={vi.fn()}
        onSend={vi.fn()}
        onCommand={vi.fn()}
        busy={false}
        canSteer={false}
        disabled={false}
        model="deepseek-flash"
        inputRef={inputRef}
      />,
    );

    globalThis.ResizeObserver ??= class {
      observe() {}
      unobserve() {}
      disconnect() {}
    };

    const editor = screen.getByRole("textbox");
    const textNode = editor.firstChild;
    expect(textNode).toBeTruthy();
    const range = document.createRange();
    range.setStart(textNode!, 1);
    range.collapse(true);
    const selection = window.getSelection();
    selection?.removeAllRanges();
    selection?.addRange(range);
    fireEvent.focus(editor);

    await waitFor(() => {
      expect(listSkills).toHaveBeenCalledWith("sess-1", expect.any(AbortSignal));
      expect(screen.getByText("claude-review")).toBeTruthy();
    });

    expect(screen.getByText("Claude")).toBeTruthy();
    expect(screen.queryByRole("combobox", { name: "Filter by source" })).toBeNull();
    expect(screen.queryByText(/^Overrides |^Shadows /)).toBeNull();
  });

  it("shows a subtle shadow indicator only when a skill overrides another copy", async () => {
    vi.mocked(listSkills).mockResolvedValue([
      {
        name: "deploy",
        description: "Workspace deploy.",
        scope: "workspace",
        source: "agents",
        shadows: [{ scope: "user", source: "agents" }],
      },
      {
        name: "review",
        description: "Workspace review.",
        scope: "workspace",
        source: "agents",
        shadows: [
          { scope: "workspace", source: "claude" },
          { scope: "user", source: "agents" },
        ],
      },
      {
        name: "lint",
        description: "Lint.",
        scope: "workspace",
        source: "agents",
        shadows: [],
      },
    ]);

    const inputRef = createRef<HTMLDivElement>();
    render(
      <Composer
        sessionId="sess-1"
        draft="$"
        setDraft={vi.fn()}
        onSend={vi.fn()}
        onCommand={vi.fn()}
        busy={false}
        canSteer={false}
        disabled={false}
        model="deepseek-flash"
        inputRef={inputRef}
      />,
    );

    globalThis.ResizeObserver ??= class {
      observe() {}
      unobserve() {}
      disconnect() {}
    };

    const editor = screen.getByRole("textbox");
    const textNode = editor.firstChild;
    const range = document.createRange();
    range.setStart(textNode!, 1);
    range.collapse(true);
    const selection = window.getSelection();
    selection?.removeAllRanges();
    selection?.addRange(range);
    fireEvent.focus(editor);

    await waitFor(() => {
      expect(screen.getByText("Overrides user/agents")).toBeTruthy();
    });
    const multiBadge = screen.getByText("Shadows 2");
    expect(multiBadge.getAttribute("title")).toBe("Overrides workspace/claude, user/agents");
  });
});
