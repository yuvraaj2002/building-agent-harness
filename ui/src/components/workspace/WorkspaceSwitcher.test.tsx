// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { WorkspaceSwitcher } from "./WorkspaceSwitcher";
import type { RunState, Session } from "../../types";

function makeSession(overrides: Partial<Session> & { id: string }): Session {
  return {
    provider: "openrouter",
    title: "Chat",
    model: "openrouter/free",
    input_tokens: 0,
    output_tokens: 0,
    total_tokens: 0,
    messages: [],
    updated_at: 1000,
    ...overrides,
  };
}

afterEach(() => {
  cleanup();
});

describe("WorkspaceSwitcher", () => {
  it("displays the selected workspace name and subtitle", () => {
    const sessions = [
      makeSession({ id: "s1", workspace: "/Users/alice/projects/alpha", updated_at: 2000 }),
    ];

    render(
      <WorkspaceSwitcher
        workspacePaths={["/Users/alice/projects/alpha"]}
        sessions={sessions}
        runs={{}}
        selectedWorkspace="/Users/alice/projects/alpha"
        onSelectWorkspace={vi.fn()}
        onAddWorkspace={vi.fn()}
      />,
    );

    const trigger = screen.getByRole("button", { name: /alpha/i });
    expect(trigger.getAttribute("aria-expanded")).toBe("false");
    expect(trigger.getAttribute("aria-haspopup")).toBe("listbox");
    expect(screen.getByText("alpha")).toBeTruthy();
    expect(screen.getByText("~/projects/alpha")).toBeTruthy();
  });

  it("opens dropdown and lists workspaces sorted by recency", () => {
    const sessions = [
      makeSession({ id: "s1", workspace: "/repos/older", updated_at: 1000 }),
      makeSession({ id: "s2", workspace: "/repos/newest", updated_at: 5000 }),
      makeSession({ id: "s3", workspace: "/repos/middle", updated_at: 3000 }),
    ];

    render(
      <WorkspaceSwitcher
        workspacePaths={["/repos/empty", "/repos/older"]}
        sessions={sessions}
        runs={{}}
        selectedWorkspace={null}
        onSelectWorkspace={vi.fn()}
        onAddWorkspace={vi.fn()}
      />,
    );

    fireEvent.click(screen.getByRole("button", { name: /All workspaces/i }));

    const options = screen.getAllByRole("option");
    // Option 0 is "All workspaces", followed by newest, middle, older, empty
    expect(options.map((el) => el.textContent)).toEqual([
      expect.stringContaining("All workspaces"),
      expect.stringContaining("newest"),
      expect.stringContaining("middle"),
      expect.stringContaining("older"),
      expect.stringContaining("empty"),
    ]);
  });

  it("selects a workspace and closes the menu", () => {
    const onSelectWorkspace = vi.fn();
    const sessions = [
      makeSession({ id: "s1", workspace: "/repos/alpha", updated_at: 2000 }),
      makeSession({ id: "s2", workspace: "/repos/beta", updated_at: 3000 }),
    ];

    render(
      <WorkspaceSwitcher
        workspacePaths={["/repos/alpha", "/repos/beta"]}
        sessions={sessions}
        runs={{}}
        selectedWorkspace={null}
        onSelectWorkspace={onSelectWorkspace}
        onAddWorkspace={vi.fn()}
      />,
    );

    fireEvent.click(screen.getByRole("button", { name: /All workspaces/i }));
    fireEvent.click(screen.getByRole("option", { name: /alpha/i }));

    expect(onSelectWorkspace).toHaveBeenCalledWith("/repos/alpha");
    expect(screen.queryByRole("listbox")).toBeNull();
  });

  it("selects 'All workspaces' when a specific workspace is active", () => {
    const onSelectWorkspace = vi.fn();
    const sessions = [
      makeSession({ id: "s1", workspace: "/repos/alpha", updated_at: 2000 }),
    ];

    render(
      <WorkspaceSwitcher
        workspacePaths={["/repos/alpha"]}
        sessions={sessions}
        runs={{}}
        selectedWorkspace="/repos/alpha"
        onSelectWorkspace={onSelectWorkspace}
        onAddWorkspace={vi.fn()}
      />,
    );

    fireEvent.click(screen.getByRole("button", { name: /alpha/i }));
    fireEvent.click(screen.getByRole("option", { name: /All workspaces/i }));

    expect(onSelectWorkspace).toHaveBeenCalledWith(null);
    expect(screen.queryByRole("listbox")).toBeNull();
  });

  it("triggers onAddWorkspace and closes the menu", () => {
    const onAddWorkspace = vi.fn();

    render(
      <WorkspaceSwitcher
        workspacePaths={["/repos/alpha"]}
        sessions={[]}
        runs={{}}
        selectedWorkspace="/repos/alpha"
        onSelectWorkspace={vi.fn()}
        onAddWorkspace={onAddWorkspace}
      />,
    );

    fireEvent.click(screen.getByRole("button", { name: /alpha/i }));
    fireEvent.click(screen.getByRole("button", { name: /Add workspace/i }));

    expect(onAddWorkspace).toHaveBeenCalledTimes(1);
    expect(screen.queryByRole("listbox")).toBeNull();
  });

  it("shows filter input when more than 4 workspaces exist, disambiguates duplicate names, and shows live dot for other running workspaces", () => {
    const paths = [
      "/repos/team-a/app",
      "/repos/team-b/app",
      "/repos/gamma",
      "/repos/delta",
      "/repos/epsilon",
    ];
    const sessions = [
      makeSession({ id: "s1", workspace: "/repos/team-a/app", updated_at: 5000 }),
      makeSession({ id: "s2", workspace: "/repos/gamma", updated_at: 4000 }),
    ];
    const runs: Record<string, RunState | undefined> = {
      s2: { startedAt: 4000, phase: "streaming", step: 1 },
    };

    render(
      <WorkspaceSwitcher
        workspacePaths={paths}
        sessions={sessions}
        runs={runs}
        selectedWorkspace="/repos/team-a/app"
        onSelectWorkspace={vi.fn()}
        onAddWorkspace={vi.fn()}
      />,
    );

    // Live dot on trigger because gamma (another workspace) is running
    expect(screen.getByLabelText("Active run in another workspace")).toBeTruthy();
    expect(screen.getByText("team-a/app")).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: /team-a\/app/i }));
    const filter = screen.getByPlaceholderText("Filter workspaces…");
    fireEvent.change(filter, { target: { value: "team-b" } });

    expect(screen.getByRole("option", { name: /team-b\/app/i })).toBeTruthy();
    expect(screen.queryByRole("option", { name: /gamma/i })).toBeNull();

    // Escape closes the dropdown
    fireEvent.keyDown(window, { key: "Escape" });
    expect(screen.queryByRole("listbox")).toBeNull();
  });
});
