import { useCallback, useEffect, useRef, useState } from "react";
import {
  createSession,
  clearSessionHistory,
  compactSession,
  deleteSession,
  getSession,
  postMessageStream,
  updateSessionModel,
} from "../api/client";
import {
  mapApiSession,
  optimisticUserMessage,
  stripLeakedThinking,
} from "../api/map";
import { readPreferences, uid } from "../config";
import type {
  ContextSnapshot,
  Message,
  RunState,
  Session,
  TokenUsage,
  ToolCall,
} from "../types";
import type { SseEvent } from "../api/types";

interface SessionOptions {
  repo?: string;
  model: string;
  baseline_sha?: string;
  exclude_local_changes?: boolean;
}
const HISTORY_KEY = "harness.chats.v2";
const ACTIVE_KEY = "harness.active-chat.v2";
function readHistory(): { id: string; title: string }[] {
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
  const [activeId, setActiveId] = useState("");
  const [runs, setRuns] = useState<Record<string, RunState | undefined>>({});
  const [booting, setBooting] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const controllers = useRef(new Map<string, AbortController>());
  const thinking = useRef(new Map<string, string>());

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
        let chats = loaded.flatMap((result) =>
          result.status === "fulfilled" ? [result.value] : [],
        );
        if (!chats.length) {
          const prefs = readPreferences();
          chats = [
            mapApiSession(
              await createSession({ model: prefs.model }),
            ),
          ];
        }
        if (alive) {
          let remembered = "";
          try {
            remembered = localStorage.getItem(ACTIVE_KEY) || "";
          } catch {
            /* optional */
          }
          setSessions(chats);
          setActiveId(
            chats.find((chat) => chat.id === remembered)?.id || chats[0].id,
          );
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
        JSON.stringify(sessions.map(({ id, title }) => ({ id, title }))),
      );
    } catch {
      /* Browsing without storage still supports live sessions. */
    }
  }, [sessions, booting]);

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
      if (event.event === "context_updated") {
        setSessions((previous) => previous.map((session) =>
          session.id === sid ? { ...session, context: data as unknown as ContextSnapshot } : session,
        ));
        return;
      }
      if (event.event === "compaction_started") {
        setRuns((previous) => ({
          ...previous,
          [sid]: { startedAt, phase: "compacting", step: previous[sid]?.step ?? 1 },
        }));
        return;
      }
      if (event.event === "compaction_completed" || event.event === "compaction_failed") {
        setRuns((previous) => ({
          ...previous,
          [sid]: { startedAt, phase: "thinking", step: previous[sid]?.step ?? 1 },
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
          [sid]: { startedAt, phase: "tool", step: previous[sid]?.step ?? 1 },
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
          [sid]: { startedAt, phase: "streaming", step: previous[sid]?.step ?? 1 },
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
        append(sid, {
          id: uid(),
          role: "system",
          content: String(data.message ?? "The run failed."),
          created_at: Date.now(),
        });
      }
    },
    [append, updateMessages],
  );

  const newSession = useCallback(async (options: SessionOptions) => {
    setError(null);
    try {
      const session = mapApiSession(await createSession(options));
      setSessions((previous) => [session, ...previous]);
      setActiveId(session.id);
      return true;
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
      return false;
    }
  }, []);

  const changeSessionModel = useCallback(async (sid: string, model: string) => {
    try {
      const current = sessions.find((session) => session.id === sid);
      const updated = mapApiSession(await updateSessionModel(sid, model), current?.title);
      setSessions((previous) => previous.map((session) =>
        session.id === sid ? { ...session, model: updated.model, context: null, updated_at: updated.updated_at } : session,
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
    async (raw: string, skillName?: string) => {
      const text = raw.trim();
      const session = sessions.find((s) => s.id === activeId);
      if (!text || !session || controllers.current.has(session.id)) return;
      const sid = session.id;
      const controller = new AbortController();
      controllers.current.set(sid, controller);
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
      const streamed: SseEvent[] = [];
      let beforeCompaction: number | undefined;
      let summaryReady = false;
      try {
        await postMessageStream(sid, text, {
          signal: controller.signal,
          skillName,
          onEvent: (event) => {
            streamed.push(event);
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
            for (const event of streamed.filter((e) => e.event === "error"))
              messages.push({
                id: uid(),
                role: "system",
                content: String(event.data.message),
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
        controllers.current.delete(sid);
        thinking.current.delete(sid);
        setRuns((previous) => ({ ...previous, [sid]: undefined }));
        updateMessages(sid, (messages) =>
          messages.map((m) => (m.streaming ? { ...m, streaming: false } : m)),
        );
      }
    },
    [activeId, sessions, append, applyEvent, updateMessages],
  );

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
          const prefs = readPreferences();
          // Deletion already succeeded; failure to open a replacement must not
          // restore the deleted chat or report that its deletion failed.
          await newSession({ model: prefs.model });
        }
      }
      return true;
    },
    [activeId, sessions, newSession],
  );

  const disconnect = useCallback(() => {
    controllers.current.get(activeId)?.abort();
  }, [activeId]);
  return {
    sessions,
    activeSession: sessions.find((s) => s.id === activeId),
    runs,
    activeRun: runs[activeId],
    canDisconnect: controllers.current.has(activeId),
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
    send,
    disconnect,
  };
}
