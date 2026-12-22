import { readSseStream } from "./sse";
import type {
  ApiSession, CompactSessionResponse, ModelContext, RegisteredWorkspace,
  SessionContextResponse, SseEvent, ToolApprovalDecision, WorkspaceSettings,
} from "./types";
import { isTauri } from "../desktop";
import type { ModelCatalog, ProviderId } from "../config";

/** Vite proxies `/api` → FastAPI; override with VITE_API_BASE for direct hits. */
const API_BASE =
  (import.meta.env.VITE_API_BASE as string | undefined)?.replace(/\/$/, "") ||
  (import.meta.env.PROD && isTauri() ? "http://127.0.0.1:8000" : "/api");

async function parseError(response: Response): Promise<string> {
  try {
    const body = (await response.json()) as { detail?: unknown };
    if (typeof body.detail === "string") return body.detail;
    if (body.detail && typeof body.detail === "object")
      return JSON.stringify(body.detail);
  } catch {
    /* ignore */
  }
  return `${response.status} ${response.statusText}`;
}

export type KeyProvider = ProviderId;

export type { ModelCatalog } from "../config";

export async function getModelCatalog(signal: AbortSignal): Promise<ModelCatalog> {
  const response = await fetch(`${API_BASE}/providers/models`, { cache: "no-store", signal });
  if (!response.ok) throw new Error(await parseError(response));
  return response.json() as Promise<ModelCatalog>;
}

export interface ProviderKeyStatus {
  provider: KeyProvider;
  status: "configured" | "not_configured" | "unavailable";
  source: "keyring" | "environment" | null;
  baseUrl: string | null;
}

export async function getProviderKeyStatuses(signal: AbortSignal): Promise<ProviderKeyStatus[]> {
  const response = await fetch(`${API_BASE}/providers/keys`, { cache: "no-store", signal });
  if (!response.ok) throw new Error(await parseError(response));
  return response.json() as Promise<ProviderKeyStatus[]>;
}

export async function saveProviderKey(input: {
  provider: KeyProvider;
  apiKey?: string;
  baseUrl?: string;
  validate?: boolean;
}): Promise<void> {
  const url = new URL(`${API_BASE}/providers/keys`, window.location.href);
  if (!["localhost", "127.0.0.1", "[::1]"].includes(url.hostname)) {
    throw new Error("API keys can only be saved through the local Harness backend.");
  }
  const response = await fetch(url, {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify(input),
    redirect: "error",
  }).catch(() => {
    throw new Error("Could not reach the Harness backend. Check that it is running and try again.");
  });
  if (!response.ok) throw new Error(await parseError(response));
  const result = await response.json().catch(() => null);
  if (result?.ok !== true || result.provider !== input.provider || typeof result.keyRef !== "string") {
    throw new Error("The Harness backend did not confirm that the API key was saved.");
  }
}

export interface SessionOptions {
  workspace_path: string;
  provider: KeyProvider;
  model: string;
}

export async function createSession(opts: SessionOptions): Promise<ApiSession> {
  const response = await fetch(`${API_BASE}/sessions`, {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({
      workspace_path: opts.workspace_path,
      provider: opts.provider,
      model: opts.model,
    }),
  });
  if (!response.ok) throw new Error(await parseError(response));
  return (await response.json()) as ApiSession;
}

export async function getSession(sessionId: string): Promise<ApiSession> {
  const response = await fetch(`${API_BASE}/sessions/${sessionId}`);
  if (!response.ok) throw new Error(await parseError(response));
  return (await response.json()) as ApiSession;
}

export async function updateSessionModel(sessionId: string, model: string, provider?: KeyProvider): Promise<ApiSession> {
  const response = await fetch(
    `${API_BASE}/sessions/${encodeURIComponent(sessionId)}`,
    {
      method: "PATCH",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ model, ...(provider ? { provider } : {}) }),
    },
  );
  if (!response.ok) throw new Error(await parseError(response));
  return response.json() as Promise<ApiSession>;
}

export async function compactSession(sessionId: string): Promise<CompactSessionResponse> {
  const response = await fetch(
    `${API_BASE}/sessions/${encodeURIComponent(sessionId)}/compact`,
    { method: "POST" },
  );
  if (!response.ok) throw new Error(await parseError(response));
  return response.json() as Promise<CompactSessionResponse>;
}

export async function clearSessionHistory(sessionId: string): Promise<ApiSession> {
  const response = await fetch(
    `${API_BASE}/sessions/${encodeURIComponent(sessionId)}/messages`,
    { method: "DELETE" },
  );
  if (response.status === 409)
    throw new Error("Wait for this chat's run to finish before clearing its history.");
  if (!response.ok) throw new Error(await parseError(response));
  return response.json() as Promise<ApiSession>;
}

export async function deleteSession(sessionId: string): Promise<void> {
  const response = await fetch(
    `${API_BASE}/sessions/${encodeURIComponent(sessionId)}`,
    { method: "DELETE" },
  );
  // A chat already deleted in another client should disappear locally as well.
  if (response.status === 404) return;
  if (response.status === 409)
    throw new Error(
      "This chat still has a run in progress. Wait for it to finish before deleting.",
    );
  if (!response.ok) throw new Error(await parseError(response));
}

export async function registerWorkspace(path: string, signal?: AbortSignal): Promise<RegisteredWorkspace> {
  const response = await fetch(`${API_BASE}/workspaces`, {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({ path }),
    signal,
  });
  if (!response.ok) throw new Error(await parseError(response));
  return response.json() as Promise<RegisteredWorkspace>;
}

export async function getWorkspaceSettings(id: string, signal?: AbortSignal): Promise<WorkspaceSettings> {
  const response = await fetch(`${API_BASE}/workspaces/${encodeURIComponent(id)}/settings`, {
    signal,
    cache: "no-store",
  });
  if (!response.ok) throw new Error(await parseError(response));
  return response.json() as Promise<WorkspaceSettings>;
}

export async function saveWorkspaceSettings(id: string, settings: WorkspaceSettings): Promise<WorkspaceSettings> {
  const response = await fetch(`${API_BASE}/workspaces/${encodeURIComponent(id)}/settings`, {
    method: "PUT",
    headers: { "content-type": "application/json" },
    body: JSON.stringify(settings),
  });
  if (!response.ok) throw new Error(await parseError(response));
  return response.json() as Promise<WorkspaceSettings>;
}

export async function deleteWorkspace(path: string): Promise<string[]> {
  const params = new URLSearchParams({ path });
  const response = await fetch(`${API_BASE}/workspaces?${params}`, { method: "DELETE" });
  if (response.status === 404) return [];
  if (response.status === 409) throw new Error("Wait for workspace runs to finish before deleting.");
  if (!response.ok) throw new Error(await parseError(response));
  const body = await response.json() as { deleted_session_ids: string[] };
  return body.deleted_session_ids;
}

export interface SkillSummary {
  name: string;
  description: string;
  scope: "user" | "workspace";
  source: "agents" | "claude" | "codex";
}

export async function listSkills(sessionId: string, signal?: AbortSignal): Promise<SkillSummary[]> {
  const response = await fetch(`${API_BASE}/skills?session_id=${encodeURIComponent(sessionId)}`, { signal });
  if (!response.ok) throw new Error(await parseError(response));
  return response.json() as Promise<SkillSummary[]>;
}

function steerUrl(sessionId: string, runId: string, steerId?: string) {
  const path = `${API_BASE}/steering/sessions/${encodeURIComponent(sessionId)}/runs/${encodeURIComponent(runId)}`;
  return steerId ? `${path}/${encodeURIComponent(steerId)}` : path;
}

export async function postSteer(sessionId: string, runId: string, content: string) {
  const response = await fetch(
    steerUrl(sessionId, runId),
    {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ session_id: sessionId, run_id: runId, content }),
    },
  );
  if (response.status === 202) {
    const body = await response.json() as { steer_id: string };
    return { steerId: body.steer_id };
  }
  const detail = await parseError(response);
  if (response.status >= 500) throw new Error(detail);
  return { error: detail };
}

export async function mutateSteer(sessionId: string, runId: string, steerId: string, content?: string) {
  const response = await fetch(steerUrl(sessionId, runId, steerId), content === undefined
    ? { method: "DELETE" }
    : {
        method: "PUT",
        headers: { "content-type": "application/json" },
        body: JSON.stringify({ content }),
      },
  );
  if (response.ok) return null;
  const error = await parseError(response);
  if (response.status >= 500) throw new Error(error);
  return { error, conflict: response.status === 409 };
}

export async function postToolApprovalDecision(
  sessionId: string, runId: string, approvalId: string, decision: ToolApprovalDecision,
): Promise<"accepted" | "not_pending"> {
  const response = await fetch(
    `${API_BASE}/sessions/${encodeURIComponent(sessionId)}/runs/${encodeURIComponent(runId)}/approvals/${encodeURIComponent(approvalId)}`,
    {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ decision }),
    },
  );
  if (response.status === 204) return "accepted";
  if (response.status === 409) return "not_pending";
  throw new Error(await parseError(response));
}

export async function postMessageStream(
  sessionId: string,
  content: string,
  handlers: {
    onEvent: (event: SseEvent) => void;
    signal?: AbortSignal;
    skillNames?: string[];
    provider?: string;
    model?: string | null;
  },
): Promise<void> {
  const response = await fetch(`${API_BASE}/sessions/${sessionId}/messages`, {
    method: "POST",
    headers: {
      "content-type": "application/json",
      accept: "text/event-stream",
    },
    body: JSON.stringify({
      content,
      skill_names: handlers.skillNames,
      ...(handlers.provider ? { provider: handlers.provider } : {}),
      ...(handlers.model ? { model: handlers.model } : {}),
    }),
    signal: handlers.signal,
  });

  if (!response.ok) {
    throw new Error(await parseError(response));
  }
  if (!response.body) {
    throw new Error("SSE response missing body");
  }

  for await (const event of readSseStream(response.body, handlers.signal)) {
    handlers.onEvent(event);
  }
}

export async function checkHealth(): Promise<boolean> {
  try {
    const response = await fetch(`${API_BASE}/health`);
    if (!response.ok) return false;
    const body = (await response.json()) as { status?: string };
    return body.status === "ok";
  } catch {
    return false;
  }
}

export async function getModelContext(model: string): Promise<ModelContext> {
  const response = await fetch(
    `${API_BASE}/models/context?model=${encodeURIComponent(model)}`,
  );
  if (!response.ok) throw new Error(await parseError(response));
  return response.json() as Promise<ModelContext>;
}

export async function getSessionContext(sessionId: string): Promise<SessionContextResponse> {
  const response = await fetch(
    `${API_BASE}/sessions/${encodeURIComponent(sessionId)}/context`,
  );
  if (!response.ok) throw new Error(await parseError(response));
  return response.json() as Promise<SessionContextResponse>;
}

export async function inspectSessionFiles(
  sessionId: string, path: string, preview: boolean, offset: number, signal: AbortSignal,
): Promise<{ entries?: string[]; next_offset?: number | null; content?: string }> {
  const params = new URLSearchParams({ path });
  if (!preview) params.set("offset", String(offset));
  const endpoint = preview ? "files/content" : "files";
  const response = await fetch(`${API_BASE}/sessions/${encodeURIComponent(sessionId)}/${endpoint}?${params}`, { signal });
  if (!response.ok) throw new Error(await parseError(response));
  return response.json();
}

export function workspaceImageUrl(sessionId: string, path: string): string {
  const params = new URLSearchParams({ path });
  return `${API_BASE}/sessions/${encodeURIComponent(sessionId)}/files/image?${params}`;
}

export interface WorkspaceChanges {
  is_git_repo: boolean;
  changes: { path: string; status: string }[];
  truncated: boolean;
}

export interface WorkspaceDiff {
  path: string;
  is_git_repo: boolean;
  kind: "text" | "binary" | "unavailable";
  diff: string | null;
  truncated: boolean;
  reason: string | null;
}

export async function getWorkspaceChanges(sessionId: string, signal: AbortSignal): Promise<WorkspaceChanges> {
  const response = await fetch(
    `${API_BASE}/sessions/${encodeURIComponent(sessionId)}/files/changes`,
    { signal, cache: "no-store" },
  );
  if (!response.ok) throw new Error(await parseError(response));
  return response.json() as Promise<WorkspaceChanges>;
}

export async function getWorkspaceDiff(sessionId: string, path: string, signal: AbortSignal): Promise<WorkspaceDiff> {
  const params = new URLSearchParams({ path });
  const response = await fetch(
    `${API_BASE}/sessions/${encodeURIComponent(sessionId)}/files/diff?${params}`,
    { signal, cache: "no-store" },
  );
  if (!response.ok) throw new Error(await parseError(response));
  return response.json() as Promise<WorkspaceDiff>;
}

export async function searchWorkspacePaths(
  sessionId: string, query: string, signal: AbortSignal,
  options?: { limit: number; includeDirectories: boolean },
): Promise<string[]> {
  const params = new URLSearchParams({ query });
  if (options) {
    params.set("limit", String(options.limit));
    params.set("include_directories", String(options.includeDirectories));
  }
  const response = await fetch(`${API_BASE}/sessions/${encodeURIComponent(sessionId)}/files/search?${params}`, { signal });
  if (!response.ok) throw new Error(await parseError(response));
  return response.json();
}
