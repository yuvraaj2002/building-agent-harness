import {afterEach, describe, expect, it, vi} from "vitest";
import {postMessageStream, updateSessionModel, listWorkspaceSessions, getWorkspaceSkillsTrust, patchWorkspaceSettings} from "./client";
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
});
