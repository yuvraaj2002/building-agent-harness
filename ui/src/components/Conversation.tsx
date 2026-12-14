import { useEffect, useId, useMemo, useRef, useState } from "react";
import {
  Check,
  ChevronRight,
  CircleAlert,
  Copy,
  FileSearch,
  LoaderCircle,
  SquareTerminal,
  Timer,
} from "lucide-react";
import type {
  Message,
  RunState,
  Session,
  ToolCall,
} from "../types";
import { groupTurns } from "../lib/transcript";
import { Markdown } from "./Markdown";
import { MessageNavigator } from "./MessageNavigator";

export function Mark({ small = false }: { small?: boolean }) {
  return (
    <span className={`brand-mark ${small ? "small" : ""}`} aria-hidden="true">
      <i /><i /><i />
    </span>
  );
}
function ToolTrace({
  call,
  result,
  live,
}: {
  call: ToolCall;
  result?: Message;
  live: boolean;
}) {
  const failed = result?.tool_result?.error != null;
  const Icon = call.name === "git_diff" ? SquareTerminal : FileSearch;
  const subject =
    typeof call.arguments.path === "string"
      ? call.arguments.path
      : typeof call.arguments.pattern === "string"
        ? call.arguments.pattern
        : "";
  return (
    <details className={`tool-trace ${failed ? "failed" : ""}`}>
      <summary>
        <Icon size={14} />
        <span className="tool-name">{call.name.replaceAll("_", " ")}</span>
        <span className="tool-subject">{subject}</span>
        <span className="tool-outcome">
          {failed ? (
            <CircleAlert size={13} />
          ) : result ? (
            <Check size={13} />
          ) : live ? (
            <LoaderCircle size={13} className="spin" />
          ) : (
            <span>Interrupted</span>
          )}
        </span>
        <ChevronRight size={12} className="detail-chevron" />
      </summary>
      <div className="tool-detail">
        <span className="eyebrow">Arguments</span>
        <pre>{JSON.stringify(call.arguments, null, 2)}</pre>
        <span className="eyebrow">{failed ? "Error" : "Result"}</span>
        <pre>
          {result?.content ??
            (live ? "Waiting for result…" : "No result received.")}
        </pre>
      </div>
    </details>
  );
}
function RunTimer({ startedAt }: { startedAt: number }) {
  const [seconds, setSeconds] = useState(() =>
    Math.floor((performance.now() - startedAt) / 1000) + 1,
  );
  useEffect(() => {
    let timeout: number;
    function tick() {
      const elapsed = performance.now() - startedAt;
      const wholeSeconds = Math.floor(elapsed / 1000);
      setSeconds(wholeSeconds + 1);
      timeout = window.setTimeout(tick, (wholeSeconds + 1) * 1000 - elapsed);
    }
    tick();
    return () => window.clearTimeout(timeout);
  }, [startedAt]);

  return (
    <span className="run-timer" role="timer" aria-label="Elapsed time">
      {seconds >= 60 && `${Math.floor(seconds / 60)}m `}{seconds % 60}s
    </span>
  );
}

function AssistantTurn({
  messages,
  run,
}: {
  messages: Message[];
  run?: RunState;
}) {
  const results = messages.filter((m) => m.role === "tool");
  const timedOut = messages.some((m) => m.stop_reason === "run_timeout");
  const compaction = messages.some((m) => m.stop_reason === "compaction_required" && m.compaction_preview_status !== "completed");
  const budget = messages.some((m) => m.stop_reason === "budget_exhausted");
  const failed = results.some((m) => m.tool_result?.error);
  const [copied, setCopied] = useState(false);
  const text = messages
    .filter((m) => m.role === "assistant" && m.content && m.stop_reason !== "compaction_required")
    .map((m) => m.content)
    .join("\n\n");
  const pairedResults = new Map(
    messages
      .flatMap((message) =>
        (message.tool_calls ?? []).map((call) => `${message.id}-${call.id}`),
      )
      .map((key, index) => [key, results[index]]),
  );
  return (
    <section className="assistant-turn">
      <div className="assistant-label" data-working={Boolean(run)}>
        <Mark small />
        <span>Harness</span>
        {run && <RunTimer startedAt={run.startedAt} />}
      </div>
      <div className="assistant-body">
        {messages
          .filter((m) => m.role === "assistant")
          .map((message) => (
            <div key={message.id}>
              {message.provider && message.model && (
                <small>{message.provider} · {message.model}</small>
              )}
              {message.thinking && (
                <details className="thinking-trace" open>
                  <summary>
                    <ChevronRight size={13} />
                    Thought process
                  </summary>
                  <p>{message.thinking}</p>
                </details>
              )}
              {message.tool_calls?.map((call) => {
                const result = pairedResults.get(`${message.id}-${call.id}`);
                return (
                  <ToolTrace
                    key={`${message.id}-${call.id}`}
                    call={call}
                    result={result}
                    live={Boolean(run)}
                  />
                );
              })}
              {message.content && (message.stop_reason !== "compaction_required" || !message.compaction_preview) && (
                <div
                  className={
                    message.stop_reason ? "run-notice" : "response-text"
                  }
                >
                  {message.stop_reason && <Timer size={15} />}
                  <Markdown source={message.content} />
                </div>
              )}
              {message.compaction_preview && (
                <details className="tool-trace">
                  <summary>
                    <Timer size={14} />
                    <span className="tool-name">
                      {message.compaction_preview_status === "completed" ? "Compacted" : "Compaction preview"}
                    </span>
                    <span className="tool-outcome">
                      {message.compaction_preview_status === "completed" ? <Check size={13} /> : <CircleAlert size={13} />}
                    </span>
                    <ChevronRight size={12} className="detail-chevron" />
                  </summary>
                  <div className="tool-detail">
                    {message.compaction_preview_status === "completed" && (
                      <p>The harness uses this summary for subsequent model calls.</p>
                    )}
                    <pre>{message.compaction_preview}</pre>
                  </div>
                </details>
              )}
            </div>
          ))}
        {run && (
          <div className="live-activity" role="status">
            <span className="activity-orb" />
            {run.phase === "compacting"
              ? "Compacting"
              : run.phase === "tool"
              ? "Exploring your workspace"
              : run.phase === "streaming"
                ? "Writing a response"
                : run.thinking
                  ? "Thinking"
                  : "Waiting for model"}
            <span className="animated-dots">…</span>
            {run.thinking && (
              <details className="live-thinking" open>
                <summary>View thinking</summary>
                <p>{run.thinking}</p>
              </details>
            )}
          </div>
        )}
        {!run && !compaction && (
          <div className="turn-footer">
            <span className={timedOut || budget || failed ? "warn-text" : ""}>
              {timedOut
                ? "Time limit reached"
                : budget
                  ? "Step limit reached"
                  : failed
                    ? "Finished with tool errors"
                    : "Completed"}
            </span>
            {text && (
              <button
                className="icon-button"
                aria-label="Copy response"
                title="Copy response"
                onClick={() => {
                  void navigator.clipboard
                    .writeText(text)
                    .then(() => setCopied(true))
                    .catch(() => setCopied(false));
                }}
              >
                {copied ? <Check size={13} /> : <Copy size={13} />}
              </button>
            )}
          </div>
        )}
      </div>
    </section>
  );
}
export function Conversation({
  session,
  run,
}: {
  session: Session;
  run?: RunState;
}) {
  const container = useRef<HTMLDivElement>(null);
  const nearBottom = useRef(true);
  const messagePrefix = useId();
  const [activeMessageId, setActiveMessageId] = useState<string>();
  const userMessages = useMemo(
    () => session.messages.filter((message) => message.role === "user"),
    [session.messages],
  );
  const messageTarget = (id: string) => `${messagePrefix}-${id}`;
  const turns = groupTurns(session.messages);
  // Keep the header mounted when the first streamed message arrives.
  if (run && turns.at(-1)?.kind !== "run") {
    turns.push({ kind: "run", key: "pending", messages: [] });
  }
  useEffect(() => {
    if (nearBottom.current)
      container.current?.scrollTo({
        top: container.current.scrollHeight,
        behavior: "instant",
      });
  }, [session.messages, run]);
  useEffect(() => {
    nearBottom.current = true;
    container.current?.scrollTo({ top: container.current.scrollHeight });
  }, [session.id]);

  function handleScroll() {
    const pane = container.current;
    if (!pane) return;
    const remaining = pane.scrollHeight - pane.scrollTop - pane.clientHeight;
    nearBottom.current = remaining < 140;
    if (remaining < 2 && pane.scrollTop > 0) {
      setActiveMessageId(userMessages.at(-1)?.id);
      return;
    }
    const readingTop = pane.getBoundingClientRect().top + 48;
    let start = 0;
    let end = userMessages.length;
    while (start < end) {
      const middle = Math.floor((start + end) / 2);
      const marker = document.getElementById(messageTarget(userMessages[middle].id));
      if (marker && marker.getBoundingClientRect().top <= readingTop) start = middle + 1;
      else end = middle;
    }
    setActiveMessageId(userMessages[Math.max(0, start - 1)]?.id);
  }

  function jumpToMessage(id: string) {
    const pane = container.current;
    const target = document.getElementById(messageTarget(id));
    if (!pane || !target) return;
    nearBottom.current = false;
    setActiveMessageId(id);
    pane.scrollTo({
      top: pane.scrollTop + target.getBoundingClientRect().top - pane.getBoundingClientRect().top - 16,
      behavior: "instant",
    });
  }

  return (
    <div className="conversation-pane" data-message-navigation={userMessages.length > 0 || undefined}>
      {userMessages.length > 0 && (
        <MessageNavigator messages={userMessages} onJump={jumpToMessage}
          activeId={userMessages.some((message) => message.id === activeMessageId)
            ? activeMessageId : userMessages.at(-1)?.id} />
      )}
      <div className="conversation-scroll" ref={container} onScroll={handleScroll}>
        <div className="conversation-content">
          {turns.map((turn, index) =>
            turn.kind === "user" ? (
              <div className="user-turn" key={turn.key} id={messageTarget(turn.key)}>
                <div className="user-message">{turn.message.content}</div>
              </div>
            ) : turn.kind === "notice" ? (
              <div role="alert" className="error-notice" key={turn.key}>
                <CircleAlert size={15} />
                <span>{turn.message.content}</span>
              </div>
            ) : (
              <AssistantTurn
                key={`reply-${turns[index - 1]?.key ?? turn.key}`}
                messages={turn.messages}
                run={index === turns.length - 1 ? run : undefined}
              />
            ),
          )}
        </div>
      </div>
    </div>
  );
}
