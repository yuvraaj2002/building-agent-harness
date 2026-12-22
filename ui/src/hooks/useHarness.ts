import { useCallback, useEffect, useRef, useState } from "react";
import {
  createSession,
  clearSessionHistory,
  compactSession,
  deleteSession,
  deleteWorkspace,
  getSession,
  postMessageStream,
  postSteer,
  mutateSteer,
  registerWorkspace,
  updateSessionModel,
  type KeyProvider,
  type SessionOptions,
} from "../api/client";
import {
  mapApiSession,
  mapApiMessages,
  optimisticUserMessage,
  stripLeakedThinking,
} from "../api/map";
import { uid } from "../config";
import type {
  ContextSnapshot,
  Message,
  RunState,
  Session,
  TokenUsage,
  ToolCall,
} from "../types";
import type { ApiMessage, SseEvent } from "../api/types";
import { useToolApprovals } from "./useToolApprovals";

type SteerStatus = "Sending" | "Pending" | "Saving…" | "Deleting…" | "Unsent" | "Delivery unknown";

interface SteerDisplay {
  text: string;
  status: SteerStatus;
  edit?: string;
}

interface SteerSubmission {
  text: string;
  id?: string;
  edit?: string;
  mutation?: "put" | "delete";
  uncertain?: boolean;
  earlyAppliedIds?: Set<string>;
}

interface SteeringRun {
  id: string;
  submission?: SteerSubmission;
}

const HISTORY_KEY = "harness.chats.v2";
const ACTIVE_KEY = "harness.active-chat.v2";
function readHistory(): { id: string; title: string; workspaceId?: string }[] {
  try {
    const saved: unknown = JSON.parse(
      localStorage.getItem(HISTORY_KEY) || "[]",
    );
    return Array.isArray(saved)
      ? saved
          .filter(
            (s) => typeof s?.id === "string" && typeof s?.title === "string",
          )
          .slice(0, 50)
      : [];
  } catch {
    return [];
  }
}

function compactionSuccess(sessionId: string, before: number, after: number) {
  return {
    id: uid(),
    sessionId,
    failed: false as const,
    before,
    after,
  };
}

export function useHarness() {
  const [compactionResult, setCompactionResult] = useState<
    | ReturnType<typeof compactionSuccess>
    | { id: string; sessionId: string; message: string; failed: true }
    | null
  >(null);

  const [sessions, setSessions] = useState<Session[]>([]);
  const [workspaceIds, setWorkspaceIds] = useState<Map<string, string>>(() => new Map());
  const [activeId, setActiveId] = useState("");
  const [runs, setRuns] = useState<Record<string, RunState | undefined>>({});
  const [steers, setSteers] = useState<Record<string, SteerDisplay | undefined>>({});
  const steeringRuns = useRef(new Map<string, SteeringRun>());
  const { approvals, applyApprovalEvent, clearApproval, decideApproval } = useToolApprovals();
  const [booting, setBooting] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const controllers = useRef(new Map<string, AbortController>());
  const [connectedSessions, setConnectedSessions] = useState<Set<string>>(() => new Set());
  const thinking = useRef(new Map<string, string>());
  const unconfiguredSessions = useRef(new Set<string>());

  useEffect(() => {
    let alive = true;
    const saved = readHistory();
    void (async () => {
      try {
        const loaded = await Promise.allSettled(
          saved.map(async (s) =>
            mapApiSession(await getSession(s.id), s.title),
          ),
        );
        const restoredIds = new Map<string, string>();
        const chats = loaded.flatMap((result, index) => {
          if (result.status !== "fulfilled") return [];
          const chat = result.value;
          const id = saved[index].workspaceId;
          if (chat.workspace && typeof id === "string" && /^[0-9a-f]{64}$/.test(id)) {
            restoredIds.set(chat.workspace, id);
          }
          return [chat];
        });
        if (alive) {
          let remembered = "";
          try {
            remembered = localStorage.getItem(ACTIVE_KEY) || "";
          } catch {
            /* optional */
          }
          setSessions(chats);
          setWorkspaceIds(restoredIds);
          setActiveId(chats.find((chat) => chat.id === remembered)?.id || chats[0]?.id || "");
          setError(null);
        }
      } catch (err) {
        if (alive) setError(String(err instanceof Error ? err.message : err));
      } finally {
        if (alive) setBooting(false);
      }
    })();
    return () => {
      alive = false;
    };
  }, []);

  useEffect(() => {
    if (booting) return;
    try {
      localStorage.setItem(
        HISTORY_KEY,
        JSON.stringify(sessions.map(({ id, title, workspace }) => ({
          id, title, workspaceId: workspace ? workspaceIds.get(workspace) : undefined,
        }))),
      );
    } catch {
      /* Browsing without storage still supports live sessions. */
    }
  }, [sessions, workspaceIds, booting]);

  useEffect(() => {
    if (booting) return;
    try {
      if (activeId) localStorage.setItem(ACTIVE_KEY, activeId);
      else localStorage.removeItem(ACTIVE_KEY);
    } catch {
      /* optional */
    }
  }, [activeId, booting]);

  const updateMessages = useCallback(
    (sid: string, update: (messages: Message[]) => Message[]) => {
      setSessions((previous) =>
        previous.map((session) =>
          session.id === sid
            ? {
                ...session,
                messages: update(session.messages),
                updated_at: Date.now(),
              }
            : session,
        ),
      );
    },
    [],
  );
  const append = useCallback(
    (sid: string, message: Message) =>
      updateMessages(sid, (messages) => [...messages, message]),
    [updateMessages],
  );

  const applyEvent = useCallback(
    (sid: string, event: SseEvent, startedAt: number) => {
      const data = event.data;
      if (event.event === "run_started" && data.session_id === sid && typeof data.run_id === "string") {
        const runId = data.run_id;
        steeringRuns.current.set(sid, { id: runId });
        setRuns((previous) => ({
          ...previous,
          [sid]: { startedAt, phase: "thinking", step: 1, runId },
        }));
        return;
      }
      if (event.event === "tool_approval_requested" || event.event === "tool_approval_resolved") {
        applyApprovalEvent(sid, steeringRuns.current.get(sid)?.id, event);
        return;
      }
      if (event.event === "user_message" && data.source === "steer") {
        const run = steeringRuns.current.get(sid);
        const [message] = mapApiMessages([data.message as ApiMessage]);
        append(sid, message);
        setRuns((previous) => ({
          ...previous,
          [sid]: { ...previous[sid], startedAt, phase: "thinking", step: previous[sid]?.step ?? 1 },
        }));
        const submission = run?.submission;
        if (run && submission?.id && submission.id === data.steer_id) {
          run.submission = undefined;
          const edit = submission.edit?.trim();
          setSteers((previous) => ({
            ...previous,
            [sid]: edit && edit !== message.content ? { text: edit, status: "Unsent" } : undefined,
          }));
        } else if (submission && !submission.id && submission.text === message.content
          && typeof data.steer_id === "string") {
          (submission.earlyAppliedIds ??= new Set()).add(data.steer_id);
        }
        return;
      }
      if (event.event === "done") {
        clearApproval(sid);
        const run = steeringRuns.current.get(sid);
        steeringRuns.current.delete(sid);
        const submission = run?.submission;
        const unapplied = typeof data.unapplied_steer === "string" ? data.unapplied_steer : undefined;
        const edit = !submission?.id || submission.id === data.unapplied_steer_id
          ? submission?.edit?.trim() : undefined;
        const text = edit || unapplied || (submission?.mutation !== "delete" && !submission?.earlyAppliedIds?.size
          ? submission?.text : undefined);
        if (text || submission) setSteers((previous) => ({
          ...previous, [sid]: text ? { text, status: "Unsent" } : undefined,
        }));
        setRuns((previous) => {
          const current = previous[sid];
          return current ? { ...previous, [sid]: { ...current, runId: undefined } } : previous;
        });
      }
      if (event.event === "context_updated") {
        setSessions((previous) => previous.map((session) =>
          session.id === sid ? { ...session, context: data as unknown as ContextSnapshot } : session,
        ));
        return;
      }
      if (event.event === "compaction_started") {
        setRuns((previous) => ({
          ...previous,
          [sid]: { ...previous[sid], startedAt, phase: "compacting", step: previous[sid]?.step ?? 1 },
        }));
        return;
      }
      if (event.event === "compaction_completed" || event.event === "compaction_failed") {
        setRuns((previous) => ({
          ...previous,
          [sid]: { ...previous[sid], startedAt, phase: "thinking", step: previous[sid]?.step ?? 1 },
        }));
        const status = event.event === "compaction_completed" ? "completed" : "failed";
        updateMessages(sid, (messages) => {
          const index = messages.findLastIndex((message) => message.stop_reason === "compaction_required");
          return messages.map((message, position) =>
            position === index
              ? { ...message, compaction_preview: String(data.message), compaction_preview_status: status }
              : message,
          );
        });
        return;
      }
      if (event.event === "thinking") {
        const text =
          (thinking.current.get(sid) || "") +
          String(data.delta ?? data.text ?? "");
        thinking.current.set(sid, text);
        setRuns((previous) => ({
          ...previous,
          [sid]: {
            ...previous[sid],
            startedAt,
            phase: "thinking",
            step: previous[sid]?.step ?? 1,
            thinking: text,
          },
        }));
        return;
      }
      const takeThinking = () => {
        const text = thinking.current.get(sid);
        thinking.current.delete(sid);
        return text || undefined;
      };
      if (event.event === "tool_call") {
        const trace = takeThinking();
        setRuns((previous) => ({
          ...previous,
          [sid]: { ...previous[sid], startedAt, phase: "tool", step: previous[sid]?.step ?? 1 },
        }));
        const call: ToolCall = {
          id: String(data.id),
          name: String(data.name),
          arguments: data.arguments as Record<string, unknown>,
        };
        updateMessages(sid, (messages) => {
          const last = messages.at(-1);
          if (
            last?.role === "assistant" &&
            !last.content &&
            last.tool_calls?.length
          ) {
            return [
              ...messages.slice(0, -1),
              {
                ...last,
                tool_calls: [...last.tool_calls, call],
                thinking: last.thinking ?? trace,
              },
            ];
          }
          return [
            ...messages,
            {
              id: uid(),
              role: "assistant",
              content: "",
              tool_calls: [call],
              thinking: trace,
              created_at: Date.now(),
            },
          ];
        });
        return;
      }
      if (event.event === "tool_result") {
        const failed = data.error != null;
        const content = failed
          ? String(data.error)
          : typeof data.result === "string"
            ? data.result
            : (JSON.stringify(data.result) ?? "");
        append(sid, {
          id: uid(),
          role: "tool",
          content,
          created_at: Date.now(),
          tool_result: {
            tool_call_id: String(data.tool_call_id),
            result: data.result,
            error: failed ? String(data.error) : undefined,
          },
        });
        return;
      }
      if (event.event === "assistant") {
        const trace = takeThinking();
        const isDelta = data.delta != null;
        setRuns((previous) => ({
          ...previous,
          [sid]: { ...previous[sid], startedAt, phase: "streaming", step: previous[sid]?.step ?? 1 },
        }));
        updateMessages(sid, (messages) => {
          const last = messages.at(-1);
          const canMerge =
            last?.role === "assistant" &&
            !last.tool_calls?.length &&
            last.streaming;
          const content = isDelta
            ? (canMerge ? last.content : "") + String(data.delta)
            : stripLeakedThinking(String(data.content ?? ""));
          const message: Message = {
            id: canMerge ? last.id : uid(),
            role: "assistant",
            content,
            thinking: (canMerge ? last.thinking : undefined) ?? trace,
            streaming: isDelta,
            created_at: canMerge ? last.created_at : Date.now(),
          };
          return canMerge
            ? [...messages.slice(0, -1), message]
            : [...messages, message];
        });
        return;
      }
      if (event.event === "budget_exhausted" || event.event === "run_timeout" || event.event === "compaction_required") {
        thinking.current.delete(sid);
        append(sid, {
          id: uid(),
          role: "assistant",
          content: String(data.message),
          stop_reason: event.event,
          steps_used: Number(data.steps_used),
          created_at: Date.now(),
        });
      }
      if (event.event === "done" && data.usage) {
        const usage = data.usage as unknown as TokenUsage;
        updateMessages(sid, (messages) => {
          const userIndex = messages.findLastIndex((m) => m.role === "user");
          const target = messages.findLastIndex(
            (m, index) => index > userIndex && m.role === "assistant",
          );
          return messages.map((message, index) =>
            index === target ? { ...message, run_usage: usage } : message,
          );
        });
      }
      if (event.event === "error") {
        clearApproval(sid);
        append(sid, {
          id: uid(),
          role: "system",
          content: String(data.message ?? "The run failed."),
          created_at: Date.now(),
        });
      }
    },
    [append, applyApprovalEvent, clearApproval, updateMessages],
  );

  const rememberWorkspace = useCallback((path: string, id: string) => {
    setWorkspaceIds(previous => previous.get(path) === id ? previous : new Map(previous).set(path, id));
  }, []);

  const newSession = useCallback(async (options: SessionOptions) => {
    const workspaceId = workspaceIds.get(options.workspace_path)
      ?? (await registerWorkspace(options.workspace_path)).id;
    rememberWorkspace(options.workspace_path, workspaceId);
    const created = await createSession(workspaceId);
    const session = {
      ...mapApiSession(created),
      provider: options.provider,
      model: options.model,
    };
    unconfiguredSessions.current.add(session.id);
    setSessions((previous) => [session, ...previous]);
    setActiveId(session.id);
    setError(null);
    return options.workspace_path;
  }, [rememberWorkspace, workspaceIds]);

  const changeSessionModel = useCallback(async (sid: string, model: string, provider?: KeyProvider) => {
    try {
      const current = sessions.find((session) => session.id === sid);
      const updated = mapApiSession(await updateSessionModel(sid, model, provider), current?.title);
      setSessions((previous) => previous.map((session) =>
        session.id === sid ? { ...session, provider: updated.provider, model: updated.model, context: null, updated_at: updated.updated_at } : session,
      ));
      setError(null);
      return true;
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
      return false;
    }
  }, [sessions]);

  const clearHistory = useCallback(async (sid: string): Promise<boolean> => {
    if (controllers.current.has(sid)) {
      setError("Wait for this chat's run to finish before clearing its history.");
      return false;
    }
    try {
      const updated = mapApiSession(await clearSessionHistory(sid), "New session");
      setSessions((previous) => previous.map((session) =>
        session.id === sid ? { ...updated, title: "New session" } : session,
      ));
      thinking.current.delete(sid);
      setError(null);
      return true;
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
      return false;
    }
  }, []);

  const compactHistory = useCallback(async (sid: string) => {
    if (controllers.current.has(sid)) return;
    setError(null);
    setCompactionResult(null);
    setRuns((previous) => ({
      ...previous,
      [sid]: { startedAt: performance.now(), phase: "compacting", step: 1 },
    }));
    try {
      const result = await compactSession(sid);
      setSessions((previous) => previous.map((session) =>
        session.id === sid ? mapApiSession(result.session, session.title) : session,
      ));
      setCompactionResult(compactionSuccess(sid, result.before.input_tokens, result.after.input_tokens));
    } catch (err) {
      setCompactionResult({
        id: uid(),
        sessionId: sid,
        message: err instanceof Error ? err.message : String(err),
        failed: true,
      });
    } finally {
      setRuns((previous) => {
        const next = { ...previous };
        delete next[sid];
        return next;
      });
    }
  }, []);

  const send = useCallback(
    async (raw: string, skillNames?: string[]) => {
      const text = raw.trim();
      const session = sessions.find((s) => s.id === activeId);
      if (!text || !session || controllers.current.has(session.id)) return;
      const sid = session.id;
      const controller = new AbortController();
      controllers.current.set(sid, controller);
      setConnectedSessions(current => new Set(current).add(sid));
      thinking.current.delete(sid);
      setError(null);
      if (!session.messages.length)
        setSessions((previous) =>
          previous.map((s) =>
            s.id === sid ? { ...s, title: text.slice(0, 46) } : s,
          ),
        );
      const startedAt = performance.now();
      append(sid, optimisticUserMessage(text));
      setRuns((previous) => ({
        ...previous,
        [sid]: { startedAt, phase: "thinking", step: 1 },
      }));
      const streamErrors: string[] = [];
      let beforeCompaction: number | undefined;
      let summaryReady = false;
      try {
        // New backend sessions are deliberately unconfigured; persist the UI's
        // selected model only when the user actually starts a turn.
        if (unconfiguredSessions.current.has(sid)) {
          await updateSessionModel(sid, session.model, session.provider as KeyProvider);
          unconfiguredSessions.current.delete(sid);
        }
        await postMessageStream(sid, text, {
          signal: controller.signal,
          skillNames,
          provider: session.provider,
          model: session.model,
          onEvent: (event) => {
            if (controller.signal.aborted) return;
            if (event.event === "error") streamErrors.push(String(event.data.message ?? "The run failed."));
            if (event.event === "compaction_required") {
              beforeCompaction = Number(event.data.input_tokens);
              summaryReady = false;
            } else if (event.event === "compaction_completed") {
              summaryReady = true;
            } else if (event.event === "context_updated" && summaryReady && beforeCompaction !== undefined) {
              // The first post-summary preflight measures the rebuilt prompt.
              setCompactionResult(compactionSuccess(sid, beforeCompaction, Number(event.data.input_tokens)));
              summaryReady = false;
            }
            applyEvent(sid, event, startedAt);
          },
        });
        clearApproval(sid);
        // Hydrate persisted budget metadata and actual results; retain thinking,
        // which the current API does not persist.
        const api = await getSession(sid);
        const mapped = mapApiSession(
          api,
          session.messages.length ? session.title : text.slice(0, 46),
        );
        setSessions((previous) =>
          previous.map((s) => {
            if (s.id !== sid) return s;
            const traces = s.messages
              .filter((m) => m.role === "assistant" && !m.stop_reason)
              .map((m) => m.thinking);
            let index = 0;
            const messages = mapped.messages.map((m) =>
              m.role === "assistant" && !m.stop_reason
                ? { ...m, thinking: traces[index++] }
                : m,
            );
            // Provider/stream failures are not necessarily part of the persisted history.
            for (const message of streamErrors)
              messages.push({
                id: uid(),
                role: "system",
                content: message,
                created_at: Date.now(),
              });
            return { ...mapped, messages };
          }),
        );
      } catch (err) {
        const message = controller.signal.aborted
          ? "Stream disconnected. The server may still be working until its run deadline."
          : err instanceof Error
            ? err.message
            : String(err);
        append(sid, {
          id: uid(),
          role: "system",
          content: message,
          created_at: Date.now(),
        });
      } finally {
        clearApproval(sid);
        controllers.current.delete(sid);
        setConnectedSessions(current => {
          const next = new Set(current);
          next.delete(sid);
          return next;
        });
        const submission = steeringRuns.current.get(sid)?.submission;
        steeringRuns.current.delete(sid);
        if (submission) {
          const text = submission.edit?.trim() || submission.text;
          setSteers((previous) => ({ ...previous, [sid]: { text, status: "Delivery unknown" } }));
        }
        thinking.current.delete(sid);
        setRuns((previous) => ({ ...previous, [sid]: undefined }));
        updateMessages(sid, (messages) =>
          messages.map((m) => (m.streaming ? { ...m, streaming: false } : m)),
        );
      }
    },
    [activeId, sessions, append, applyEvent, clearApproval, updateMessages],
  );

  const steer = (sid: string, text: string): boolean => {
    const run = steeringRuns.current.get(sid);
    if (!run || run.submission || !text) return false;
    const submission: SteerSubmission = { text };
    run.submission = submission;
    setError(null);
    setSteers((previous) => ({ ...previous, [sid]: { text, status: "Sending" } }));
    void postSteer(sid, run.id, text).then(
      (result) => {
        // SSE can apply or return the message before its HTTP response arrives.
        if (steeringRuns.current.get(sid) !== run || run.submission !== submission) return;
        if (result.error !== undefined) {
          run.submission = undefined;
          setError(`Steering request rejected: ${result.error}`);
        } else if (submission.earlyAppliedIds?.has(result.steerId)) {
          run.submission = undefined;
          setSteers((previous) => ({ ...previous, [sid]: undefined }));
          return;
        } else {
          submission.id = result.steerId;
        }
        setSteers((previous) => ({
          ...previous, [sid]: { text, status: result.error === undefined ? "Pending" : "Unsent" },
        }));
      },
      () => {
        if (steeringRuns.current.get(sid) !== run || run.submission !== submission) return;
        setSteers((previous) => ({ ...previous, [sid]: { text, status: "Delivery unknown" } }));
      },
    );
    return true;
  };

  const editSteer = (sid: string, value?: string) => {
    const submission = steeringRuns.current.get(sid)?.submission;
    if (!submission?.id || submission.mutation || submission.uncertain) return;
    submission.edit = value;
    setSteers((previous) => ({
      ...previous, [sid]: { text: submission.text, status: "Pending", edit: value },
    }));
  };

  const changeSteer = async (sid: string, operation: "put" | "delete") => {
    const run = steeringRuns.current.get(sid);
    const submission = run?.submission;
    if (!run || !submission?.id || submission.mutation || submission.uncertain) return;
    const content = operation === "put" ? submission.edit?.trim() : undefined;
    if (operation === "put" && !content) return;
    submission.mutation = operation;
    setError(null);
    setSteers((previous) => ({
      ...previous, [sid]: { text: submission.text, status: operation === "put" ? "Saving…" : "Deleting…" },
    }));
    const isCurrent = () => steeringRuns.current.get(sid) === run && run.submission === submission;
    try {
      const result = await mutateSteer(sid, run.id, submission.id, content);
      if (!isCurrent()) return;
      if (result) {
        if (!result.conflict) submission.mutation = undefined;
        submission.uncertain = result.conflict;
        setError(result.conflict ? "The steering message is no longer pending." : result.error);
        setSteers((previous) => ({
          ...previous,
          [sid]: { text: submission.text, status: result.conflict ? "Delivery unknown" : "Pending", edit: submission.edit },
        }));
        return;
      }
      if (content === undefined) {
        run.submission = undefined;
        setSteers((previous) => ({ ...previous, [sid]: undefined }));
      } else {
        submission.text = content;
        submission.edit = undefined;
        submission.mutation = undefined;
        setSteers((previous) => ({ ...previous, [sid]: { text: content, status: "Pending" } }));
      }
    } catch {
      if (!isCurrent()) return;
      submission.uncertain = true;
      setSteers((previous) => ({ ...previous, [sid]: { text: submission.text, status: "Delivery unknown" } }));
    }
  };

  const dismissSteer = (sid: string) => {
    if (steeringRuns.current.get(sid)?.submission) return;
    setSteers((previous) => ({ ...previous, [sid]: undefined }));
  };

  const removeSession = useCallback(
    async (sid: string): Promise<boolean> => {
      if (controllers.current.has(sid)) {
        setError("Wait for this chat's run to finish before deleting it.");
        return false;
      }
      try {
        await deleteSession(sid);
      } catch (err) {
        setError(err instanceof Error ? err.message : String(err));
        return false;
      }
      const remaining = sessions.filter((session) => session.id !== sid);
      setSessions((previous) =>
        previous.filter((session) => session.id !== sid),
      );
      thinking.current.delete(sid);
      setSteers((previous) => {
        const next = { ...previous };
        delete next[sid];
        return next;
      });
      setRuns((previous) => {
        const next = { ...previous };
        delete next[sid];
        return next;
      });
      setError(null);
      if (activeId === sid) {
        setActiveId((current) =>
          current === sid ? (remaining[0]?.id ?? "") : current,
        );
        if (!remaining.length) {
        }
      }
      return true;
    },
    [activeId, sessions],
  );

  const disconnect = useCallback(() => {
    controllers.current.get(activeId)?.abort();
    clearApproval(activeId);
  }, [activeId, clearApproval]);
  const removeWorkspace = useCallback(async (path: string): Promise<boolean> => {
    const localIds = sessions.filter((item) => item.workspace === path).map((item) => item.id);
    if (localIds.some((id) => controllers.current.has(id))) {
      setError("Wait for workspace runs to finish before deleting.");
      return false;
    }
    try {
      // Older saved chats may predate workspace IDs. Resolve via registration;
      // never send a project path to the destructive endpoint.
      const workspaceId = workspaceIds.get(path) ?? (await registerWorkspace(path)).id;
      const deleted = new Set([...localIds, ...await deleteWorkspace(workspaceId)]);
      const remaining = sessions.filter((item) => !deleted.has(item.id));
      setSessions((previous) => previous.filter((item) => !deleted.has(item.id)));
      setWorkspaceIds((previous) => {
        const next = new Map(previous);
        next.delete(path);
        return next;
      });
      for (const id of deleted) thinking.current.delete(id);
      setSteers((previous) => Object.fromEntries(Object.entries(previous).filter(([id]) => !deleted.has(id))));
      setRuns((previous) => Object.fromEntries(Object.entries(previous).filter(([id]) => !deleted.has(id))));
      setError(null);
      if (deleted.has(activeId)) {
        setActiveId(remaining[0]?.id ?? "");
      }
      return true;
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
      return false;
    }
  }, [activeId, sessions, workspaceIds]);

  return {
    sessions,
    workspaceIds,
    rememberWorkspace,
    activeSession: sessions.find((s) => s.id === activeId),
    runs,
    activeRun: runs[activeId],
    activeApproval: approvals.get(activeId),
    decideApproval,
    canDisconnect: connectedSessions.has(activeId),
    booting,
    error,
    dismissError: () => setError(null),
    selectSession: setActiveId,
    newSession,
    changeSessionModel,
    clearHistory,
    compactHistory,
    compactionResult,
    dismissCompaction: () => setCompactionResult(null),
    removeSession,
    removeWorkspace,
    send,
    steer,
    editSteer,
    changeSteer,
    steers,
    dismissSteer,
    disconnect,
  };
}
