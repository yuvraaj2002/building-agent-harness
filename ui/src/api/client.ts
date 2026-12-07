import { readSseStream } from "./sse";
import type { ApiSession, SseEvent } from "./types";

/** Vite proxies `/api` → FastAPI; override with VITE_API_BASE for direct hits. */
const API_BASE =
  (import.meta.env.VITE_API_BASE as string | undefined)?.replace(/\/$/, "") ||
  "/api";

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

export async function createSession(opts: {
  repo?: string | null;
  model?: string | null;
}): Promise<ApiSession> {
  const response = await fetch(`${API_BASE}/sessions`, {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({
      repo: opts.repo ?? null,
      model: opts.model ?? null,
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

export async function postMessageStream(
  sessionId: string,
  content: string,
  handlers: {
    onEvent: (event: SseEvent) => void;
    signal?: AbortSignal;
    maxSteps?: number;
    maxRunSeconds?: number;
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
      max_steps: handlers.maxSteps,
      max_run_seconds: handlers.maxRunSeconds,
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
