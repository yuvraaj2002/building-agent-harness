// @vitest-environment jsdom
import {act, cleanup, renderHook, waitFor} from "@testing-library/react";
import {afterEach, beforeEach, expect, it, vi} from "vitest";
import {useHarness} from "./useHarness";
import * as api from "../api/client";
vi.mock("../api/client", () => ({
 listWorkspaces: vi.fn(), listWorkspaceSessions: vi.fn(), getSession: vi.fn(), updateSessionModel: vi.fn(),
 registerWorkspace: vi.fn(), createSession: vi.fn(), clearSessionHistory: vi.fn(), compactSession: vi.fn(),
 deleteSession: vi.fn(), deleteWorkspace: vi.fn(), postMessageStream: vi.fn(), postSteer: vi.fn(), mutateSteer: vi.fn(), postToolApprovalDecision: vi.fn(),
}));
const summary = {id: "s", title: "Saved title", created_at: new Date().toISOString(), updated_at: new Date().toISOString()};
const session = { ...summary, workspace: "/repo", provider: "deepseek", model: "deepseek-v4-pro", messages: [], input_tokens: 0, output_tokens: 0, total_tokens: 0};
beforeEach(() => {
 vi.resetAllMocks();
 const values = new Map<string,string>();
 vi.stubGlobal("localStorage", {getItem: (key: string) => values.get(key) ?? null, setItem: (key: string, value: string) => values.set(key,value), removeItem: (key: string) => values.delete(key)});
 vi.mocked(api.listWorkspaces).mockResolvedValue({items: [{id: "w", path: "/repo"}]});
 vi.mocked(api.listWorkspaceSessions).mockResolvedValue({items: [summary], next_cursor: "next"});
 vi.mocked(api.getSession).mockResolvedValue(session);
 vi.mocked(api.updateSessionModel).mockResolvedValue(session);
});
afterEach(() => {cleanup(); vi.unstubAllGlobals();});
it("discovers server conversations and lazily loads only the selection", async () => {
 vi.mocked(api.listWorkspaceSessions).mockResolvedValue({items: [summary, {...summary, id: "other"}], next_cursor: null});
 const {result} = renderHook(useHarness);
 await waitFor(() => expect(result.current.activeSession?.model).toBe("deepseek-v4-pro"));
 expect(api.getSession).toHaveBeenCalledTimes(1);
 expect(result.current.sessions).toHaveLength(2);
});
it("blocks sends when a model save fails", async () => {
 const {result} = renderHook(useHarness);
 await waitFor(() => expect(result.current.activeSession?.model).toBe("deepseek-v4-pro"));
 vi.mocked(api.updateSessionModel).mockRejectedValue(new Error("save failed"));
 await act(async () => { await result.current.changeSessionModel("s", "new-model", "deepseek"); });
 await act(async () => { await result.current.send("keep my draft"); });
 expect(api.postMessageStream).not.toHaveBeenCalled();
});
it("keeps sidebar entries after a temporary discovery outage", async () => {
 const {result} = renderHook(useHarness);
 await waitFor(() => expect(result.current.activeSession?.model).toBe("deepseek-v4-pro"));
 vi.mocked(api.listWorkspaces).mockRejectedValue(new Error("offline"));
 act(() => result.current.retry());
 await waitFor(() => expect(result.current.error).toBe("offline"));
 expect(result.current.sessions).toHaveLength(1);
});
it("loads another page without hydrating its transcript", async () => {
 const {result} = renderHook(useHarness);
 await waitFor(() => expect(result.current.activeSession?.model).toBe("deepseek-v4-pro"));
 vi.mocked(api.listWorkspaceSessions).mockResolvedValue({items: [{...summary, id: "older"}], next_cursor: null});
 await act(async () => { await result.current.loadMore("/repo"); });
 expect(result.current.sessions).toHaveLength(2);
 expect(api.getSession).toHaveBeenCalledTimes(1);
});
it("waits for pending settings before posting a message", async () => {
 const {result} = renderHook(useHarness);
 await waitFor(() => expect(result.current.activeSession?.model).toBe("deepseek-v4-pro"));
 let resolve!: (value: typeof session) => void;
 vi.mocked(api.updateSessionModel).mockImplementation(() => new Promise(done => { resolve = done; }));
 let save!: Promise<boolean>;
 act(() => { save = result.current.changeSessionModel("s", "new-model", "deepseek"); });
 let send!: Promise<void>;
 act(() => { send = result.current.send("hello"); });
 expect(api.postMessageStream).not.toHaveBeenCalled();
 await waitFor(() => expect(resolve).toBeTypeOf("function"));
 await act(async () => { resolve({...session, model: "new-model"}); await save; await send; });
 expect(api.postMessageStream).toHaveBeenCalledTimes(1);
});
it("acknowledges drafts only after the backend accepts the run", async () => {
 const {result} = renderHook(useHarness);
 await waitFor(() => expect(result.current.activeSession?.model).toBe("deepseek-v4-pro"));
 const accepted = vi.fn();
 vi.mocked(api.postMessageStream).mockImplementation(async (_id, _content, handlers) => {
   expect(accepted).not.toHaveBeenCalled();
   handlers.onEvent({event: "run_started", data: {run_id: "r1", session_id: "s"}});
   handlers.onEvent({event: "user_message", data: {message: {role: "user", content: "hello"}}});
 });
 await act(async () => { await result.current.send("hello", [], accepted); });
 expect(accepted).toHaveBeenCalledTimes(1);
});
