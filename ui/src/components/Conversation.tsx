import { useEffect, useId, useMemo, useRef, useState } from "react";
import {
  Check,
  ChevronRight,
  CircleAlert,
  Copy,
  FileSearch,
  FileText,
  FilePenLine,
  FolderOpen,
  GitBranch,
  LoaderCircle,
  SquareTerminal,
  Timer,
  Zap,
} from "lucide-react";
import type {
  Message,
  RunState,
  Session,
  ToolCall,
} from "../types";
import { formatDuration, groupTurns } from "../lib/transcript";
import { Markdown } from "./Markdown";
import { MessageNavigator } from "./MessageNavigator";
import { MascotAvatar } from "./HarnessMascot";
interface ToolEntry {
  call: ToolCall;
  result?: Message;
  skipped: boolean;
}

function toolSubject(call: ToolCall) {
  const { path, pattern, name, files } = call.arguments;
  if (call.name === "read_files" && Array.isArray(files)) {
    const first = files[0]?.path;
    if (typeof first === "string") {
      return files.length === 1 ? first : `${first} +${files.length - 1} more`;
    }
  }
  return [path, pattern, name].find((value): value is string => typeof value === "string") ?? "";
}

function toolPresentation(name: string) {
  switch (name) {
    case "read_file": return { label: "Reading file", Icon: FileText };
    case "read_files": return { label: "Reading files", Icon: FileText };
    case "list_files": return { label: "Browsing files", Icon: FolderOpen };
    case "search_files": return { label: "Searching files", Icon: FileSearch };
    case "apply_patch": return { label: "Patching files", Icon: FilePenLine };
    case "git_diff": return { label: "Reviewing changes", Icon: GitBranch };
    case "git_status": return { label: "Checking Git status", Icon: GitBranch };
    case "git_show": return { label: "Inspecting commit", Icon: GitBranch };
    default: return { label: name.replaceAll("_", " "), Icon: SquareTerminal };
  }
}

function ToolActivity({ entries, live }: { entries: ToolEntry[]; live: boolean }) {
  const [open, setOpen] = useState(false);
  const latest = entries[entries.length - 1];
  const { call } = latest;
  const running = live && !latest.result && !latest.skipped;
  const errors = entries.filter((entry) => entry.result?.tool_result?.error != null).length;
  const subject = toolSubject(call);
  const { label, Icon } = toolPresentation(call.name);
  return (
    <div className="tool-activity">
      <button type="button" className="tool-toggle" aria-expanded={open} onClick={() => setOpen(!open)}>
        <Icon size={14} />
        <span className="tool-current" key={entries.length} aria-live="polite">
          <span className="tool-name">{label}</span>
          {subject && <span className="tool-subject" title={subject}>{subject}</span>}
        </span>
        {running && <LoaderCircle size={12} className="spin" />}
        {latest.skipped ? "Skipped" : !live && !latest.result ? "Interrupted" : null}
        {errors > 0 && <span className="warn-text">{errors} failed</span>}
        <span className="tool-count">{entries.length} {entries.length === 1 ? "call" : "calls"}</span>
        <ChevronRight size={13} className="detail-chevron" />
      </button>
      {open && (
        <div className="tool-history">
          {entries.map((entry, index) => (
            <ToolTrace key={index} {...entry} live={live} />
          ))}
        </div>
      )}
    </div>
  );
}

function ToolTrace({ call, result, live, skipped }: ToolEntry & { live: boolean }) {
  const failed = result?.tool_result?.error != null;
  const { label, Icon } = toolPresentation(call.name);
  const subject = toolSubject(call);
  return (
    <details className={`tool-trace ${failed ? "failed" : ""}`}>
      <summary>
        <Icon size={14} />
        <span className="tool-name">{label}</span>
        <span className="tool-subject">{subject}</span>
        <span className="tool-outcome">
          {skipped ? "Skipped" : failed ? (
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
            (skipped ? "Tool was not run." : live ? "Waiting for result…" : "No result received.")}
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
  const [activityOpen, setActivityOpen] = useState(false);
  const activityId = useId();
  const last = messages.at(-1);
  const answer = last?.role === "assistant" && last.content && !last.stop_reason
    && !last.tool_calls?.length && !last.skipped_tool_calls?.length ? last : undefined;
  const hasActivity = messages.some(m => m.role === "tool" ||
    m.role === "assistant" && (m !== answer || Boolean(m.thinking)));
  const timedOut = messages.some((m) => m.stop_reason === "run_timeout");
  const compaction = messages.some((m) => m.stop_reason === "compaction_required" && m.compaction_preview_status !== "completed");
  const budget = messages.some((m) => m.stop_reason === "budget_exhausted");
  const failed = results.some((m) => m.tool_result?.error);
  const [copied, setCopied] = useState(false);
  const text = messages
    .filter((m) => m.role === "assistant" && m.content && m.stop_reason !== "compaction_required")
    .map((m) => m.content)
    .join("\n\n");
  const entries: ToolEntry[] = [];
  let firstToolMessage: Message | undefined;
  for (const message of messages) {
    if (message.role === "assistant") {
      for (const call of message.tool_calls ?? []) {
        entries.push({ call, skipped: false });
      }
      for (const call of message.skipped_tool_calls ?? []) {
        entries.push({ call, skipped: true });
      }
      if (entries.length) firstToolMessage ??= message;
    }
  }
  for (const entry of entries) {
    entry.result = results.find(result => result.tool_result?.tool_call_id === entry.call.id);
  }
  // Only advertise a tool as running while it really has no result.
  const activeEntry = run?.phase === "tool"
    ? entries.find(entry => !entry.result && !entry.skipped) : undefined;
  const action = activeEntry ? toolPresentation(activeEntry.call.name) : undefined;
  const ActionIcon = action?.Icon ?? (run ? LoaderCircle : Check);
  const actionSubject = activeEntry ? toolSubject(activeEntry.call) : "";
  const source = messages.findLast((message) => message.role === "assistant" && message.provider && message.model);
  return (
    <section className="assistant-turn">
      <div className="assistant-label" data-working={Boolean(run)}>
        <MascotAvatar phase={run?.phase} />
        <span>Harness</span>
        {run && <RunTimer startedAt={run.startedAt} />}
      </div>
      <div className="assistant-body">
        {(hasActivity || run) && <div className="turn-activity">
          <button className="activity-summary" type="button" aria-expanded={activityOpen}
            aria-controls={activityId} onClick={() => setActivityOpen(!activityOpen)}>
            <ActionIcon size={14} className={run && !action ? "spin" : undefined}/>
            <span aria-live="polite">{action?.label ?? (run ? run.phase === "streaming" ? "Writing response" : run.phase === "compacting" ? "Compacting context" : "Preparing next step" : "Activity")}</span>
            {actionSubject && <span className="tool-subject" title={actionSubject}>{actionSubject}</span>}
            <span className="activity-meta">{entries.length ? entries.length + " tool calls" : "Thought process"}{failed ? " · tool errors" : ""}</span>
            <ChevronRight size={13} className="detail-chevron"/>
          </button>
          <div id={activityId} className="activity-timeline" hidden={!activityOpen}>
        {messages
          .filter((m) => m.role === "assistant" && m !== answer)
          .flatMap((message) => [
            (message.content || message.thinking || message.compaction_preview) && <div key={message.id}>
              {message.thinking && (
                <ThinkingTrace text={message.thinking} />
              )}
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
            </div>,
            message === firstToolMessage && (
              <ToolActivity key="activity" entries={entries} live={Boolean(run)} />
            ),
          ])}
        {run?.thinking ? <ThinkingTrace text={run.thinking} live /> : run && (run.phase !== "tool" || !entries.length) && (
          <div className="live-activity" role="status">
            <span className="activity-orb" />
            {run.phase === "compacting"
              ? "Compacting"
              : run.phase === "tool"
              ? "Exploring your workspace"
              : run.phase === "streaming"
                ? "Writing a response"
                : "Waiting for model"}
            <span className="animated-dots">…</span>
          </div>
        )}
            {answer?.thinking && <ThinkingTrace text={answer.thinking}/>}
          </div>
        </div>}
        {answer && <div className="response-text final-response"><Markdown source={answer.content}/></div>}
        {!run && !compaction && (
          <div className="turn-footer">
            {(timedOut || budget || failed) && (
              <span className="warn-text">
                {timedOut ? "Time limit reached" : budget ? "Step limit reached" : "Finished with tool errors"}
              </span>
            )}
            {source?.provider && (
              <span className="turn-source" title={source.provider}>
                {source.provider === "groq" && <Zap size={14} aria-label="Groq" />}
                {["deepseek", "openrouter", "ollama", "openai", "google"].includes(source.provider) && (
                  <img src={`/providers/${source.provider}.png`} alt={source.provider} />
                )}
                <span title={source.model ?? undefined}>{source.model}</span>
              </span>
            )}
            {source?.duration_ms != null && (
              <span className="turn-duration" title="Elapsed time for this turn">
                {formatDuration(source.duration_ms)}
              </span>
            )}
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
function ThinkingTrace({ text, live = false }: { text: string; live?: boolean }) {
  return (
    <details className="thinking-trace" open={live}>
      <summary>
        <ChevronRight size={13} className="thinking-chevron" aria-hidden="true" />
        {live && <span className="activity-orb" aria-hidden="true" />}
        <span>{live ? "Thinking…" : "Reasoning"}</span>
      </summary>
      <p>{text}</p>
    </details>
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
  const responses = useMemo(() => {
    const result: Record<string, string> = {};
    let current: string | undefined;
    for (const message of session.messages) {
      if (message.role === "user") current = message.id;
      else if (current && message.role === "assistant" && message.content && !message.stop_reason) {
        result[current] = result[current] ? result[current] + " " + message.content : message.content;
      }
    }
    return result;
  }, [session.messages]);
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
        <MessageNavigator messages={userMessages} responses={responses} onJump={jumpToMessage}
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
