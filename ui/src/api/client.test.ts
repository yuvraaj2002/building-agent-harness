import {afterEach, describe, expect, it, vi} from "vitest";
import {
  checkoutWorkspaceBranch,
  commitAndPushWorkspace,
  getSkillSearchStatus,
  getWorkspaceInspector,
  getWorkspaceSkillsTrust,
  listWorkspaceSessions,
  openWorkspaceTarget,
  patchWorkspaceSettings,
  postMessageStream,
  updateSessionModel,
} from "./client";
afterEach(() => vi.unstubAllGlobals());
const json = (value: unknown) => new Response(JSON.stringify(value));
describe("session API contracts", () => {
  it("preserves unrelated overrides when saving a model", async () => {
    const fetcher = vi.fn().mockResolvedValueOnce(json({overrides: {agent: {max_steps: 3}, disabled_tools: ["read_files"]}}))
      .mockResolvedValueOnce(json({provider: "deepseek", model: "deepseek-v4-pro"}))
      .mockResolvedValueOnce(json({id: "session"}));
    vi.stubGlobal("fetch", fetcher);
    await updateSessionModel("session", "deepseek-v4-pro", "deepseek");
    expect(fetcher.mock.calls[1][0]).toBe("/api/sessions/session/settings");
    expect(fetcher.mock.calls[1][1].method).toBe("PUT");
    expect(JSON.parse(fetcher.mock.calls[1][1].body)).toEqual({agent: {max_steps: 3}, disabled_tools: ["read_files"], provider: "deepseek", model: "deepseek-v4-pro"});
  });
  it("sends only message and skill inputs", async () => {
    const fetcher = vi.fn().mockResolvedValue(new Response('event: done\ndata: {}\n\n'));
    vi.stubGlobal("fetch", fetcher);
    await postMessageStream("session", "hello", {skillNames: ["explain"], onEvent: vi.fn()});
    expect(JSON.parse(fetcher.mock.calls[0][1].body)).toEqual({content: "hello", skill_names: ["explain"]});
  });
  it("rejects incomplete streams without retrying", async () => {
    const fetcher = vi.fn().mockResolvedValue(new Response('event: assistant\ndata: {"delta":"hello"}\n\n'));
    vi.stubGlobal("fetch", fetcher);
    await expect(postMessageStream("session", "hello", {onEvent: vi.fn()})).rejects.toThrow("interrupted");
    expect(fetcher).toHaveBeenCalledTimes(1);
  });
  it("passes opaque pagination cursors", async () => {
    const fetcher = vi.fn().mockResolvedValue(json({items: [], next_cursor: null}));
    vi.stubGlobal("fetch", fetcher);
    await listWorkspaceSessions("workspace", "opaque+cursor");
    expect(fetcher.mock.calls[0][0]).toContain("cursor=opaque%2Bcursor");
  });
  it("fetches workspace skills trust status and patches trust_workspace_skills", async () => {
    const trustPayload = {
      trust_workspace_skills: null,
      workspace_skills: [{name: "lint", description: "Run lint", source: "agents", overrides_user_skill: true}],
    };
    const fetcher = vi.fn()
      .mockResolvedValueOnce(json(trustPayload))
      .mockResolvedValueOnce(json({trust_workspace_skills: true}));
    vi.stubGlobal("fetch", fetcher);

    const trust = await getWorkspaceSkillsTrust("ws-1");
    expect(trust).toEqual(trustPayload);
    expect(fetcher.mock.calls[0][0]).toBe("/api/workspaces/ws-1/skills-trust");

    await patchWorkspaceSettings("ws-1", {trust_workspace_skills: true});
    expect(fetcher.mock.calls[1][0]).toBe("/api/workspaces/ws-1/settings");
    expect(fetcher.mock.calls[1][1].method).toBe("PATCH");
    expect(JSON.parse(fetcher.mock.calls[1][1].body)).toEqual({trust_workspace_skills: true});
  });
  it("fetches skill search status for a session", async () => {
    const statusPayload = {
      search_mode: "hybrid",
      model_id: "BAAI/bge-small-en-v1.5",
      fastembed_available: true,
      total_model_invocable: 12,
      indexed_count: 10,
      pending_count: 2,
      catalog_count: 5,
      omitted_count: 7,
    };
    const fetcher = vi.fn().mockResolvedValueOnce(json(statusPayload));
    vi.stubGlobal("fetch", fetcher);

    const status = await getSkillSearchStatus("sess-1");
    expect(status).toEqual(statusPayload);
    expect(fetcher.mock.calls[0][0]).toBe("/api/skills/search-status?session_id=sess-1");
  });
  it("fetches workspace inspector data with no-store cache", async () => {
    const payload = {
      machine_name: "MacBook Pro",
      workspace_path: "/repos/harness",
      editors: [{id: "vscode", label: "VS Code"}],
      git: {
        is_git_repo: true,
        branch: "main",
        detached: false,
        upstream: "origin/main",
        branches: ["main"],
        ahead: 1,
        behind: 0,
        changed_files: 2,
        insertions: 10,
        deletions: 3,
        has_uncommitted_changes: true,
      },
    };
    const fetcher = vi.fn().mockResolvedValueOnce(json(payload));
    vi.stubGlobal("fetch", fetcher);

    const controller = new AbortController();
    const res = await getWorkspaceInspector("ws/1", controller.signal);
    expect(res).toEqual(payload);
    expect(fetcher).toHaveBeenCalledWith(
      "/api/workspaces/ws%2F1/inspector",
      {signal: controller.signal, cache: "no-store"},
    );
  });
  it("opens a workspace target via POST", async () => {
    const fetcher = vi.fn().mockResolvedValueOnce(json({opened: true, target: "cursor"}));
    vi.stubGlobal("fetch", fetcher);

    const res = await openWorkspaceTarget("ws/1", "cursor");
    expect(res).toEqual({opened: true, target: "cursor"});
    expect(fetcher.mock.calls[0][0]).toBe("/api/workspaces/ws%2F1/open");
    expect(fetcher.mock.calls[0][1].method).toBe("POST");
    expect(JSON.parse(fetcher.mock.calls[0][1].body)).toEqual({target: "cursor"});
  });
  it("checks out a workspace branch via POST", async () => {
    const payload = {
      branch: "feature/inspector",
      git: {
        is_git_repo: true,
        branch: "feature/inspector",
        detached: false,
        upstream: null,
        branches: ["main", "feature/inspector"],
        ahead: 0,
        behind: 0,
        changed_files: 0,
        insertions: 0,
        deletions: 0,
        has_uncommitted_changes: false,
      },
    };
    const fetcher = vi.fn().mockResolvedValueOnce(json(payload));
    vi.stubGlobal("fetch", fetcher);

    const res = await checkoutWorkspaceBranch("ws-1", "feature/inspector");
    expect(res).toEqual(payload);
    expect(fetcher.mock.calls[0][0]).toBe("/api/workspaces/ws-1/git/checkout");
    expect(fetcher.mock.calls[0][1].method).toBe("POST");
    expect(JSON.parse(fetcher.mock.calls[0][1].body)).toEqual({branch: "feature/inspector"});
  });
  it("commits and pushes workspace changes via POST", async () => {
    const payload = {
      committed: true,
      pushed: false,
      commit_sha: "abc1234567890",
      branch: "main",
      error: "rejected (non-fast-forward)",
      git: {
        is_git_repo: true,
        branch: "main",
        detached: false,
        upstream: "origin/main",
        branches: ["main"],
        ahead: 1,
        behind: 0,
        changed_files: 0,
        insertions: 0,
        deletions: 0,
        has_uncommitted_changes: false,
      },
    };
    const fetcher = vi.fn().mockResolvedValueOnce(json(payload));
    vi.stubGlobal("fetch", fetcher);

    const res = await commitAndPushWorkspace("ws-1", {
      message: "feat: inspector",
      stage_all: true,
      push: true,
    });
    expect(res).toEqual(payload);
    expect(fetcher.mock.calls[0][0]).toBe("/api/workspaces/ws-1/git/commit-push");
    expect(fetcher.mock.calls[0][1].method).toBe("POST");
    expect(JSON.parse(fetcher.mock.calls[0][1].body)).toEqual({
      message: "feat: inspector",
      stage_all: true,
      push: true,
    });
  });
});
