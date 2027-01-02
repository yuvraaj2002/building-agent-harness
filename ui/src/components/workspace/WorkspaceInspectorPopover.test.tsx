// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { createRef } from "react";
import {
  WorkspaceInspectorPopover,
  clearWorkspaceInspectorCache,
  prefetchWorkspaceInspector,
} from "./WorkspaceInspectorPopover";
import type { WorkspaceGitStatus, WorkspaceInspectorResponse } from "../../api/types";
import * as client from "../../api/client";

vi.mock("../../api/client", async () => {
  const actual = await vi.importActual<typeof import("../../api/client")>("../../api/client");
  return {
    ...actual,
    getWorkspaceInspector: vi.fn(),
    openWorkspaceTarget: vi.fn(),
    checkoutWorkspaceBranch: vi.fn(),
    commitAndPushWorkspace: vi.fn(),
  };
});

const mockedGetInspector = vi.mocked(client.getWorkspaceInspector);
const mockedOpenTarget = vi.mocked(client.openWorkspaceTarget);
const mockedCheckout = vi.mocked(client.checkoutWorkspaceBranch);
const mockedCommitPush = vi.mocked(client.commitAndPushWorkspace);

function makeGit(overrides: Partial<WorkspaceGitStatus> = {}): WorkspaceGitStatus {
  return {
    is_git_repo: true,
    branch: "main",
    detached: false,
    upstream: "origin/main",
    branches: ["main", "feature/ui"],
    ahead: 2,
    behind: 1,
    changed_files: 4,
    insertions: 1205,
    deletions: 188,
    has_uncommitted_changes: true,
    ...overrides,
  };
}

function makeInspector(overrides: Partial<WorkspaceInspectorResponse> = {}): WorkspaceInspectorResponse {
  return {
    machine_name: "Yuvraj's MacBook",
    workspace_path: "/repos/building-agent-harness",
    editors: [
      { id: "vscode", label: "VS Code" },
      { id: "cursor", label: "Cursor" },
      { id: "zed", label: "Zed" },
    ],
    git: makeGit(),
    ...overrides,
  };
}

function renderPopover(props?: {
  onClose?: () => void;
  onOpenChanges?: () => void;
}) {
  const anchorRef = createRef<HTMLButtonElement>();
  const onClose = props?.onClose ?? vi.fn();
  const onOpenChanges = props?.onOpenChanges ?? vi.fn();
  render(
    <div>
      <button ref={anchorRef} type="button">Toggle</button>
      <WorkspaceInspectorPopover
        workspaceId="ws-1"
        anchorRef={anchorRef}
        onClose={onClose}
        onOpenChanges={onOpenChanges}
      />
    </div>,
  );
  return { anchorRef, onClose, onOpenChanges };
}

const storage = new Map<string, string>();

beforeEach(() => {
  clearWorkspaceInspectorCache();
  storage.clear();
  vi.stubGlobal("localStorage", {
    getItem: (key: string) => storage.get(key) ?? null,
    setItem: (key: string, value: string) => {
      storage.set(key, value);
    },
    removeItem: (key: string) => {
      storage.delete(key);
    },
    clear: () => {
      storage.clear();
    },
  });
  vi.clearAllMocks();
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("WorkspaceInspectorPopover", () => {
  it("renders machine name, editors, and formatted git diff stats", async () => {
    mockedGetInspector.mockResolvedValueOnce(makeInspector());
    renderPopover();

    expect(await screen.findByText("Yuvraj's MacBook")).toBeTruthy();
    expect(screen.getByText("Yuvraj's MacBook").getAttribute("title")).toBe(
      "/repos/building-agent-harness",
    );
    expect(screen.getByRole("button", { name: "Open in VS Code" })).toBeTruthy();
    expect(screen.getByText("main")).toBeTruthy();
    expect(screen.getByText("↑2")).toBeTruthy();
    expect(screen.getByText("↓1")).toBeTruthy();
    expect(screen.getByText("vs origin/main")).toBeTruthy();
    expect(screen.getByText("+1,205")).toBeTruthy();
    expect(screen.getByText("-188")).toBeTruthy();
  });

  it("opens Finder and persists preferred editor selection in localStorage", async () => {
    mockedGetInspector.mockResolvedValueOnce(makeInspector());
    mockedOpenTarget.mockResolvedValue({ opened: true, target: "finder" });
    renderPopover();

    await screen.findByText("Yuvraj's MacBook");
    fireEvent.click(screen.getByRole("button", { name: "Open workspace folder" }));
    await waitFor(() => expect(mockedOpenTarget).toHaveBeenCalledWith("ws-1", "finder"));

    fireEvent.click(screen.getByRole("button", { name: "Choose editor" }));
    fireEvent.click(screen.getByRole("menuitem", { name: "Cursor" }));

    await waitFor(() => expect(mockedOpenTarget).toHaveBeenCalledWith("ws-1", "cursor"));
    expect(localStorage.getItem("harness.preferredEditor")).toBe("cursor");
    expect(screen.getByRole("button", { name: "Open in Cursor" })).toBeTruthy();
  });

  it("shows empty editor message when no editors are detected", async () => {
    mockedGetInspector.mockResolvedValueOnce(makeInspector({ editors: [] }));
    renderPopover();

    expect(await screen.findByText("No editor detected")).toBeTruthy();
  });

  it("checks out a branch and handles checkout errors inline", async () => {
    const manyBranches = [
      "main",
      "feature/ui",
      "fix/1",
      "fix/2",
      "fix/3",
      "fix/4",
      "fix/5",
      "fix/6",
      "fix/7",
    ];
    mockedGetInspector.mockResolvedValueOnce(
      makeInspector({ git: makeGit({ branches: manyBranches }) }),
    );
    mockedCheckout
      .mockRejectedValueOnce(new Error("Uncommitted changes conflict"))
      .mockResolvedValueOnce({
        branch: "feature/ui",
        git: makeGit({ branch: "feature/ui", branches: manyBranches, ahead: 0, behind: 0 }),
      });

    renderPopover();
    await screen.findByText("main");

    fireEvent.click(screen.getByRole("button", { name: /^main/ }));
    const search = screen.getByLabelText("Filter branches");
    fireEvent.change(search, { target: { value: "feature" } });
    fireEvent.click(screen.getByRole("menuitem", { name: "feature/ui" }));

    const alert = await screen.findByRole("alert");
    expect(alert.textContent).toContain("Uncommitted changes conflict");

    fireEvent.click(screen.getByRole("menuitem", { name: "feature/ui" }));
    await waitFor(() => expect(mockedCheckout).toHaveBeenCalledTimes(2));
    await waitFor(() => expect(screen.getByRole("button", { name: /^feature\/ui/ })).toBeTruthy());
  });

  it("submits commit & push and displays partial failure while updating git state", async () => {
    mockedGetInspector.mockResolvedValueOnce(makeInspector());
    mockedCommitPush.mockResolvedValueOnce({
      committed: true,
      pushed: false,
      commit_sha: "abc1234567890",
      branch: "main",
      error: "non-fast-forward",
      git: makeGit({
        ahead: 3,
        behind: 0,
        changed_files: 0,
        insertions: 0,
        deletions: 0,
        has_uncommitted_changes: false,
      }),
    });

    renderPopover();
    await screen.findByText("main");

    fireEvent.click(screen.getByRole("button", { name: "Commit & push" }));
    const input = screen.getByLabelText("Commit message");
    fireEvent.change(input, { target: { value: "feat: add inspector" } });
    fireEvent.click(screen.getAllByRole("button", { name: "Commit & push" })[1]);

    const alert = await screen.findByRole("alert");
    expect(alert.textContent).toBe("Committed abc1234, push failed: non-fast-forward");
    expect(mockedCommitPush).toHaveBeenCalledWith("ws-1", {
      message: "feat: add inspector",
      stage_all: true,
      push: true,
    });
    expect(screen.getByText("Clean")).toBeTruthy();
    expect(screen.getByText("↑3")).toBeTruthy();
    expect(
      (screen.getByRole("button", { name: "Push" }) as HTMLButtonElement).disabled,
    ).toBe(false);
  });

  it("shows full commit+push, commit-only, and push-only feedback states", async () => {
    mockedGetInspector.mockResolvedValueOnce(makeInspector());
    mockedCommitPush
      .mockResolvedValueOnce({
        committed: true,
        pushed: true,
        commit_sha: "deadbeef123",
        branch: "main",
        error: null,
        git: makeGit({ changed_files: 0, insertions: 0, deletions: 0, ahead: 0, has_uncommitted_changes: false }),
      })
      .mockResolvedValueOnce({
        committed: true,
        pushed: false,
        commit_sha: "cafebabe456",
        branch: "main",
        error: null,
        git: makeGit({ changed_files: 0, insertions: 0, deletions: 0, ahead: 1, has_uncommitted_changes: false }),
      })
      .mockResolvedValueOnce({
        committed: false,
        pushed: true,
        commit_sha: null,
        branch: "main",
        error: null,
        git: makeGit({ changed_files: 0, insertions: 0, deletions: 0, ahead: 0, has_uncommitted_changes: false }),
      });

    renderPopover();
    await screen.findByText("main");

    fireEvent.click(screen.getByRole("button", { name: "Commit & push" }));
    fireEvent.change(screen.getByLabelText("Commit message"), { target: { value: "first" } });
    fireEvent.click(screen.getAllByRole("button", { name: "Commit & push" })[1]);
    expect((await screen.findByRole("status")).textContent).toBe(
      "Committed deadbee and pushed to main",
    );

    fireEvent.click(screen.getByLabelText("Push"));
    fireEvent.change(screen.getByLabelText("Commit message"), { target: { value: "second" } });
    fireEvent.click(screen.getByRole("button", { name: "Commit" }));
    expect((await screen.findByRole("status")).textContent).toBe("Committed cafebab");

    fireEvent.click(screen.getByLabelText("Push"));
    fireEvent.click(screen.getByRole("button", { name: "Push" }));
    expect((await screen.findByRole("status")).textContent).toBe("Pushed to main");
  });

  it("triggers onOpenChanges when Changes row is clicked", async () => {
    mockedGetInspector.mockResolvedValueOnce(makeInspector());
    const { onOpenChanges } = renderPopover();

    await screen.findByText("Changes");
    fireEvent.click(screen.getByRole("button", { name: /Changes/ }));
    expect(onOpenChanges).toHaveBeenCalledTimes(1);
  });

  it("shows non-git fallback when workspace is not a Git repository", async () => {
    mockedGetInspector.mockResolvedValueOnce(
      makeInspector({
        git: makeGit({
          is_git_repo: false,
          branch: null,
          upstream: null,
          branches: [],
          ahead: 0,
          behind: 0,
          changed_files: 0,
          insertions: 0,
          deletions: 0,
          has_uncommitted_changes: false,
        }),
      }),
    );
    renderPopover();

    expect(await screen.findByText("Not a Git repository")).toBeTruthy();
    expect(screen.queryByRole("button", { name: /Changes/ })).toBeNull();
  });

  it("dismisses on Escape and outside click, but not on anchor toggle click", async () => {
    mockedGetInspector.mockResolvedValueOnce(makeInspector());
    const { anchorRef, onClose } = renderPopover();
    await screen.findByText("Yuvraj's MacBook");

    fireEvent.mouseDown(anchorRef.current!);
    expect(onClose).not.toHaveBeenCalled();

    fireEvent.mouseDown(document.body);
    expect(onClose).toHaveBeenCalledTimes(1);

    fireEvent.keyDown(window, { key: "Escape" });
    expect(onClose).toHaveBeenCalledTimes(2);
  });

  it("shows retry button on load error", async () => {
    mockedGetInspector
      .mockRejectedValueOnce(new Error("Backend offline"))
      .mockResolvedValueOnce(makeInspector());

    renderPopover();
    const alert = await screen.findByRole("alert");
    expect(alert.textContent).toContain("Backend offline");

    fireEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(await screen.findByText("Yuvraj's MacBook")).toBeTruthy();
  });

  it("opens immediately from prefetch cache while silently refreshing and preserves cache on refresh failure", async () => {
    const initial = makeInspector({ machine_name: "Cached MacBook" });
    let resolveRefresh!: (value: WorkspaceInspectorResponse) => void;
    const refreshPromise = new Promise<WorkspaceInspectorResponse>((resolve) => {
      resolveRefresh = resolve;
    });

    mockedGetInspector
      .mockResolvedValueOnce(initial)
      .mockReturnValueOnce(refreshPromise);

    prefetchWorkspaceInspector("ws-1");
    await waitFor(() => expect(mockedGetInspector).toHaveBeenCalledTimes(1));

    renderPopover();
    expect(screen.queryByText("Loading workspace…")).toBeNull();
    expect(screen.getByText("Cached MacBook")).toBeTruthy();

    resolveRefresh(makeInspector({ machine_name: "Updated MacBook" }));
    expect(await screen.findByText("Updated MacBook")).toBeTruthy();

    cleanup();

    mockedGetInspector.mockRejectedValueOnce(new Error("Transient failure"));
    renderPopover();
    expect(screen.queryByText("Loading workspace…")).toBeNull();
    expect(screen.getByText("Updated MacBook")).toBeTruthy();

    await waitFor(() => expect(mockedGetInspector).toHaveBeenCalledTimes(3));
    expect(screen.getByText("Updated MacBook")).toBeTruthy();
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("renders IDE brand icons for vscode, cursor, zed, and windsurf", async () => {
    mockedGetInspector.mockResolvedValueOnce(
      makeInspector({
        editors: [
          { id: "vscode", label: "VS Code" },
          { id: "cursor", label: "Cursor" },
          { id: "zed", label: "Zed" },
          { id: "windsurf", label: "Windsurf" },
        ],
      }),
    );

    renderPopover();
    await screen.findByRole("button", { name: "Open in VS Code" });
    expect(document.querySelector('[data-editor-icon="vscode"]')).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: "Choose editor" }));
    for (const id of ["vscode", "cursor", "zed", "windsurf"]) {
      expect(
        document.querySelector(`[role="menuitem"] [data-editor-icon="${id}"]`),
      ).toBeTruthy();
    }
  });
});
