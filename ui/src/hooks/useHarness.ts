import { useCallback, useEffect, useRef, useState } from "react";
import {
  createSession,
  listWorkspaces,
  listWorkspaceSessions,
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
  const sessionSnapshot = useRef(sessions);
  useEffect(() => { sessionSnapshot.current = sessions; }, [sessions]);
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
  const [saving, setSaving] = useState<Record<string, boolean>>({});
  const saves = useRef(new Map<string, Promise<boolean>>());
  const failedSaves = useRef(new Set<string>());
  const failedSelections = useRef(new Map<string, {model: string; provider: KeyProvider}>());
  const mutations = useRef(new Set<string>());
  const deletedWorkspaces = useRef(new Set<string>());
  const registryReady = useRef(false);
  const loaded = useRef(new Set<string>());
  const [loadingSession, setLoadingSession] = useState<string | null>(null);
  const [cursors, setCursors] = useState<Record<string, string | null>>({});
  const [discovery, setDiscovery] = useState(0);
  const [workspacePaths, setWorkspacePaths] = useState<string[]>([]);
  const [paging, setPaging] = useState<Record<string, boolean>>({});
  const summarySession = (item: {id: string; title: string; updated_at: string}, workspace: string): Session => ({
    id: item.id, title: item.title, workspace, updated_at: Date.parse(item.updated_at),
    provider: "", model: "", messages: [], input_tokens: 0, output_tokens: 0, total_tokens: 0,
  });

  useEffect(() => {
    let alive = true;
    void (async () => {
      setBooting(true);
      try {
        // Legacy browser history is only a discovery hint; the server remains authoritative.
        {
          try {
            const hints = [...JSON.parse(localStorage.getItem(HISTORY_KEY) || "[]"), ...JSON.parse(localStorage.getItem("harness.legacy-pending") || "[]")]
              .filter((hint: {workspaceId?: string}) => !hint.workspaceId) as {id: string}[];
            const seen = new Set<string>();
            const failed: {id: string}[] = [];
            for (const hint of hints) {
              if (!hint || typeof hint.id !== "string" || seen.has(hint.id)) continue;
              seen.add(hint.id);
              try {
                const old = await getSession(hint.id);
                if (old.workspace) await registerWorkspace(old.workspace);
              } catch { failed.push(hint); }
            }
            localStorage.setItem("harness.legacy-pending", JSON.stringify(failed));
          } catch { /* optional legacy hint */ }
        }
        const {items} = await listWorkspaces();
        registryReady.current = true;
        setError(null);
        const pages = await Promise.allSettled(items.map(item => listWorkspaceSessions(item.id)));
        if (!alive) return;
        setWorkspaceIds(new Map(items.map(item => [item.path, item.id])));
        setWorkspacePaths(items.map(item => item.path));
        const summaries: Session[] = [];
        const next: Record<string, string | null> = {};
        pages.forEach((page, index) => {
          const workspace = items[index];
          if (page.status === "fulfilled") {
            summaries.push(...page.value.items.map(item => summarySession(item, workspace.path)));
            next[workspace.path] = page.value.next_cursor;
          } else setError("Some workspace conversations could not be loaded. Retry to refresh.");
        });
        setCursors(next);
        setSessions(previous => [...summaries.map(item => previous.find(old => old.id === item.id) ?? item),
          ...previous.filter(item => !summaries.some(summary => summary.id === item.id) && items.some(workspace => workspace.path === item.workspace))]);
        let remembered = "";
        try { remembered = localStorage.getItem(ACTIVE_KEY) || ""; } catch { /* optional */ }
        let restoredId = "";
        if (remembered && !summaries.some(item => item.id === remembered)) {
          try {
            const api = await getSession(remembered);
            if (!alive) return;
            if (items.some(item => item.path === api.workspace)) {
              const restored = mapApiSession(api);
              restoredId = restored.id;
              loaded.current.add(restored.id);
              setSessions(previous => previous.some(item => item.id === restored.id) ? previous : [...previous, restored]);
              setActiveId(current => current || restored.id);
            }
          } catch { /* Missing remembered selection does not hide the server list. */ }
        }
        setActiveId(current => {
          const retained = sessionSnapshot.current.find(item => item.id === current);
          if (summaries.some(item => item.id === current) || (retained && items.some(workspace => workspace.path === retained.workspace))) return current;
          return restoredId || summaries.find(item => item.id === remembered)?.id || summaries[0]?.id || "";
        });
      } catch (err) {
        if (alive) setError(err instanceof Error ? err.message : String(err));
      } finally { if (alive) setBooting(false); }
    })();
    return () => { alive = false; };
  }, [discovery]);

  useEffect(() => {
    if (!activeId || loaded.current.has(activeId)) return;
    let alive = true;
    setLoadingSession(activeId);
    void getSession(activeId).then(api => {
      if (!alive) return;
      loaded.current.add(activeId);
      setSessions(previous => previous.map(item => item.id === activeId ? mapApiSession(api) : item));
    }).catch(err => { if (alive) setError(String(err instanceof Error ? err.message : err)); })
      .finally(() => { if (alive) setLoadingSession(null); });
    return () => { alive = false; };
  }, [activeId, discovery]);

  const loadMore = async (path: string) => {
    const cursor = cursors[path];
    const id = workspaceIds.get(path);
    if (!cursor || !id || paging[path]) return;
    setPaging(previous => ({...previous, [path]: true}));
    try {
      const page = await listWorkspaceSessions(id, cursor);
      if (deletedWorkspaces.current.has(path)) return;
      setSessions(previous => [...previous, ...page.items.filter(item => !previous.some(old => old.id === item.id)).map(item => summarySession(item, path))]);
      setCursors(previous => ({...previous, [path]: page.next_cursor}));
    } catch (err) { setError(err instanceof Error ? err.message : String(err)); }
    finally { setPaging(previous => ({...previous, [path]: false})); }
  };

  useEffect(() => {
    if (booting || !registryReady.current) return;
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

  const changeSessionModel = useCallback((sid: string, model: string, provider?: KeyProvider): Promise<boolean> => {
    if (controllers.current.has(sid) || mutations.current.has(sid)) return Promise.resolve(false);
    const previous = saves.current.get(sid) ?? Promise.resolve(true);
    setSaving(current => ({...current, [sid]: true}));
    const task = previous.then(async () => {
      try {
        if (!provider) throw new Error("Select a provider and model together.");
        const updated = mapApiSession(await updateSessionModel(sid, model, provider));
        setSessions(current => current.map(session => session.id === sid ? {...session, provider: updated.provider, model: updated.model, context: null} : session));
        failedSaves.current.delete(sid);
        failedSelections.current.delete(sid);
        setError(null);
        return true;
      } catch (err) {
        failedSaves.current.add(sid);
        if (provider) failedSelections.current.set(sid, {model, provider});
        setError(err instanceof Error ? err.message : String(err));
        return false;
      }
    });
    saves.current.set(sid, task);
    void task.finally(() => {
      if (saves.current.get(sid) === task) {
        saves.current.delete(sid);
        setSaving(current => ({...current, [sid]: false}));
      }
    });
    return task;
  }, []);

  const newSession = useCallback(async (options: SessionOptions) => {
    const workspaceId = workspaceIds.get(options.workspace_path)
      ?? (await registerWorkspace(options.workspace_path)).id;
    deletedWorkspaces.current.delete(options.workspace_path);
    rememberWorkspace(options.workspace_path, workspaceId);
    const created = await createSession(workspaceId);
    const session = mapApiSession(created);
    loaded.current.add(session.id);
    setWorkspacePaths(previous => previous.includes(options.workspace_path) ? previous : [...previous, options.workspace_path]);
    setSessions((previous) => [session, ...previous]);
    setActiveId(session.id);
    setError(null);
    const ok = await changeSessionModel(session.id, options.model, options.provider);
    if (!ok) throw new Error("Session created, but its model could not be saved. Select a model to retry.");
    return options.workspace_path;
  }, [rememberWorkspace, workspaceIds, changeSessionModel]);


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
    if (controllers.current.has(sid) || saves.current.has(sid) || mutations.current.has(sid)) return;
    mutations.current.add(sid);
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
      mutations.current.delete(sid);
      setRuns((previous) => {
        const next = { ...previous };
        delete next[sid];
        return next;
      });
    }
  }, []);

  const send = useCallback(
    async (raw: string, skillNames?: string[], onAccepted?: () => void) => {
      const text = raw.trim();
      const session = sessions.find((s) => s.id === activeId);
      if (!text || !session || controllers.current.has(session.id)) return;
      const sid = session.id;
      if (!loaded.current.has(sid) || mutations.current.has(sid)) return;
      const pendingSave = saves.current.get(sid);
      if (pendingSave && !(await pendingSave)) return;
      if (failedSaves.current.has(sid) || (!pendingSave && (!session.model || !session.provider))) {
        setError("Save a provider and model before sending.");
        return;
      }
      if (controllers.current.has(sid) || saves.current.has(sid) || mutations.current.has(sid)) return;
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
      let accepted = false;
      const acknowledge = () => {
        if (accepted) return;
        accepted = true;
        onAccepted?.();
      };
      try {
        await postMessageStream(sid, text, {
          signal: controller.signal,
          skillNames,
          onEvent: (event) => {
            if (controller.signal.aborted) return;
            if (
              event.event === "run_started" ||
              (event.event === "user_message" && !event.data.source)
            ) {
              acknowledge();
            }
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
        try {
          const persisted = mapApiSession(await getSession(sid));
          setSessions(previous => previous.map(item => item.id === sid ? persisted : item));
        } catch { /* Keep visible partial output when history is unavailable. */ }
        setError(message);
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
      if (controllers.current.has(sid) || saves.current.has(sid) || mutations.current.has(sid)) {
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
    if (localIds.some((id) => controllers.current.has(id) || saves.current.has(id))) {
      setError("Wait for workspace runs to finish before deleting.");
      return false;
    }
    try {
      // Older saved chats may predate workspace IDs. Resolve via registration;
      // never send a project path to the destructive endpoint.
      const workspaceId = workspaceIds.get(path) ?? (await registerWorkspace(path)).id;
      const deleted = new Set([...localIds, ...await deleteWorkspace(workspaceId)]);
      deletedWorkspaces.current.add(path);
      const remaining = sessions.filter((item) => !deleted.has(item.id));
      setSessions((previous) => previous.filter((item) => !deleted.has(item.id)));
      setWorkspacePaths(previous => previous.filter(item => item !== path));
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
    workspacePaths,
    cursors,
    paging,
    loadMore,
    retry: () => {
      const selection = failedSelections.current.get(activeId);
      if (selection) { void changeSessionModel(activeId, selection.model, selection.provider); return; }
      setError(null); setDiscovery(value => value + 1);
    },
    loadingSession,
    saving,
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
