import { type ReactNode, useEffect, useId, useLayoutEffect, useMemo, useRef, useState } from "react";
import {
  BookOpen,
  Check,
  ChevronRight,
  CircleAlert,
  Copy,
  LoaderCircle,
  Terminal,
  Timer,
  Zap,
} from "lucide-react";
import type {
  Message,
  RunState,
  Session,
  ToolCall,
} from "../../types";
import { formatDuration, groupTurns } from "../../lib/transcript";
import { Markdown } from "./Markdown";
import { MessageNavigator } from "./MessageNavigator";
import { MascotAvatar } from "../common/HarnessMascot";
import { WorkspacePathIcon } from "../workspace/WorkspacePathIcon";

interface ToolEntry {
  call: ToolCall;
  result?: Message;
  skipped: boolean;
}

interface ToolDescription {
  verb: string;
  liveVerb: string;
  kind: "file" | "command" | "search" | "list" | "git" | "skill" | "generic";
  filePath?: string;
  label: string;
  range?: string;
  extraCount?: number;
  title?: string;
}

const COMMAND_TOOLS = new Set(["run_command", "bash", "shell", "execute_command", "sh"]);

function isToolError(result?: Message): boolean {
  return Boolean(result?.tool_result?.error);
}

function fileBasename(filePath: string): string {
  const normalized = filePath.replaceAll("\\", "/").replace(/\/+$/, "");
  if (!normalized) return filePath;
  const idx = normalized.lastIndexOf("/");
  return idx >= 0 ? normalized.slice(idx + 1) : normalized;
}

function asNonNegativeInt(value: unknown): number | undefined {
  return typeof value === "number" && Number.isFinite(value) && value >= 0
    ? Math.trunc(value)
    : undefined;
}

function formatLineRange(args: Record<string, unknown>): string {
  const startLine = asNonNegativeInt(args.start_line);
  const endLine = asNonNegativeInt(args.end_line);
  if (startLine != null && endLine != null) {
    return startLine === endLine ? `#L${startLine}` : `#L${startLine}-${endLine}`;
  }
  if (startLine != null) return `#L${startLine}`;
  if (endLine != null) return `#L1-${endLine}`;

  const offset = asNonNegativeInt(args.offset);
  const limit = asNonNegativeInt(args.limit);
  if (offset != null && limit != null && limit > 0) {
    const start = offset === 0 ? 1 : offset;
    const end = start + limit - 1;
    return start === end ? `#L${start}` : `#L${start}-${end}`;
  }
  if (offset != null && offset > 0) return `#L${offset}`;
  return "";
}

function normalizePatchPath(raw: string): string {
  const trimmed = raw.trim();
  if (trimmed.startsWith("a/") || trimmed.startsWith("b/")) return trimmed.slice(2);
  return trimmed;
}

function parsePatchInfo(patch: string): {
  paths: string[];
  action: "Edited" | "Created" | "Deleted";
  liveAction: "Editing" | "Creating" | "Deleting";
} {
  const paths: string[] = [];
  const addPath = (raw: string) => {
    const clean = normalizePatchPath(raw);
    if (clean && clean !== "/dev/null" && !paths.includes(clean)) {
      paths.push(clean);
    }
  };
  let sawAdd = false;
  let sawDelete = false;
  let sawUpdate = false;
  let lastOldPath: string | null = null;

  for (const line of patch.split(/\r?\n/)) {
    if (line.startsWith("*** Add File:")) {
      sawAdd = true;
      addPath(line.slice("*** Add File:".length));
      lastOldPath = null;
    } else if (line.startsWith("*** Update File:")) {
      sawUpdate = true;
      addPath(line.slice("*** Update File:".length));
      lastOldPath = null;
    } else if (line.startsWith("*** Delete File:")) {
      sawDelete = true;
      addPath(line.slice("*** Delete File:".length));
      lastOldPath = null;
    } else if (line.startsWith("--- ")) {
      lastOldPath = line.slice(4).trim();
      if (lastOldPath !== "/dev/null") addPath(lastOldPath);
    } else if (line.startsWith("+++ ")) {
      const newPath = line.slice(4).trim();
      if (lastOldPath === "/dev/null" && newPath !== "/dev/null") {
        sawAdd = true;
      } else if (newPath === "/dev/null" && lastOldPath && lastOldPath !== "/dev/null") {
        sawDelete = true;
      } else if (newPath !== "/dev/null") {
        sawUpdate = true;
      }
      if (newPath !== "/dev/null") addPath(newPath);
      lastOldPath = null;
    }
  }

  if (sawAdd && !sawUpdate && !sawDelete) {
    return { paths, action: "Created", liveAction: "Creating" };
  }
  if (sawDelete && !sawUpdate && !sawAdd) {
    return { paths, action: "Deleted", liveAction: "Deleting" };
  }
  return { paths, action: "Edited", liveAction: "Editing" };
}

function describeToolCall(call: ToolCall): ToolDescription {
  const args = call.arguments;

  if (call.name === "read_files" && Array.isArray(args.files)) {
    const validFiles = args.files.filter(
      (item): item is Record<string, unknown> =>
        typeof item === "object" &&
        item !== null &&
        typeof (item as Record<string, unknown>).path === "string" &&
        ((item as Record<string, unknown>).path as string).length > 0,
    );
    if (validFiles.length > 0) {
      const first = validFiles[0];
      const fullPath = first.path as string;
      const range = formatLineRange(first);
      const extraCount = validFiles.length > 1 ? validFiles.length - 1 : 0;
      return {
        verb: "Analyzed",
        liveVerb: "Analyzing",
        kind: "file",
        filePath: fullPath,
        label: fileBasename(fullPath),
        range: range || undefined,
        extraCount: extraCount || undefined,
        title: validFiles.map((file) => String(file.path)).join(", "),
      };
    }
  }

  if (call.name === "read_file" || call.name === "read_files") {
    const fullPath = typeof args.path === "string" ? args.path : "";
    const range = fullPath ? formatLineRange(args) : "";
    return {
      verb: "Analyzed",
      liveVerb: "Analyzing",
      kind: "file",
      filePath: fullPath || undefined,
      label: fullPath ? fileBasename(fullPath) : "",
      range: range || undefined,
      title: fullPath || undefined,
    };
  }

  if (call.name === "write_file" || call.name === "edit_file" || call.name === "apply_patch") {
    const isWrite = call.name === "write_file";
    const argPath = typeof args.path === "string" ? args.path : "";
    const patchText = typeof args.patch === "string" ? args.patch : "";
    const patchInfo = patchText ? parsePatchInfo(patchText) : undefined;
    const allPaths = argPath
      ? [argPath, ...(patchInfo?.paths.filter((p) => p !== argPath) ?? [])]
      : (patchInfo?.paths ?? []);
    const fullPath = allPaths[0] ?? "";
    const extraCount = allPaths.length > 1 ? allPaths.length - 1 : 0;
    const verb = isWrite ? "Created" : (patchInfo?.action ?? "Edited");
    const liveVerb = isWrite ? "Creating" : (patchInfo?.liveAction ?? "Editing");
    return {
      verb,
      liveVerb,
      kind: "file",
      filePath: fullPath || undefined,
      label: fullPath ? fileBasename(fullPath) : "",
      extraCount: extraCount || undefined,
      title: allPaths.length > 1 ? allPaths.join(", ") : fullPath || undefined,
    };
  }

  if (call.name === "search_files" || call.name === "glob_files") {
    const pattern = [args.pattern, args.query]
      .find((value): value is string => typeof value === "string" && value.length > 0) ?? "";
    const searchPath = typeof args.path === "string" ? args.path : "";
    const title = [pattern, searchPath && `in ${searchPath}`].filter(Boolean).join(" ");
    return {
      verb: "Searched",
      liveVerb: "Searching",
      kind: "search",
      label: pattern || searchPath,
      title: title || undefined,
    };
  }

  if (call.name === "list_files") {
    const dirPath = typeof args.path === "string" && args.path.length > 0 ? args.path : ".";
    return {
      verb: "Listed",
      liveVerb: "Listing",
      kind: "list",
      label: dirPath,
      title: dirPath,
    };
  }

  if (COMMAND_TOOLS.has(call.name)) {
    const command = [args.command, args.cmd, args.CommandLine, args.toolSummary, args.summary]
      .find((value): value is string => typeof value === "string" && value.trim().length > 0)
      ?.trim() ?? "";
    const summary = typeof args.toolSummary === "string" && args.toolSummary.trim()
      ? args.toolSummary.trim()
      : undefined;
    return {
      verb: "Ran",
      liveVerb: "Running",
      kind: "command",
      label: command,
      title: summary && summary !== command ? `${summary}: ${command}` : command || undefined,
    };
  }

  if (call.name === "git_diff") {
    const path = typeof args.path === "string" ? args.path : "";
    return {
      verb: "Reviewed diff",
      liveVerb: "Reviewing diff",
      kind: "git",
      label: path,
      title: path || undefined,
    };
  }
  if (call.name === "git_status") {
    const path = typeof args.path === "string" ? args.path : "";
    return {
      verb: "Checked Git status",
      liveVerb: "Checking Git status",
      kind: "git",
      label: path,
      title: path || undefined,
    };
  }
  if (call.name === "git_show") {
    const rev = [args.revision, args.path]
      .find((value): value is string => typeof value === "string" && value.length > 0) ?? "";
    return {
      verb: "Inspected commit",
      liveVerb: "Inspecting commit",
      kind: "git",
      label: rev,
      title: rev || undefined,
    };
  }
  if (call.name === "git_log") {
    const path = typeof args.path === "string" ? args.path : "";
    return {
      verb: "Checked Git log",
      liveVerb: "Checking Git log",
      kind: "git",
      label: path,
      title: path || undefined,
    };
  }

  if (call.name === "load_skill") {
    const skillName = typeof args.name === "string" ? args.name.trim() : "";
    const resourcePath = typeof args.resource_path === "string" ? args.resource_path.trim() : "";
    if (resourcePath) {
      return {
        verb: "Loaded resource",
        liveVerb: "Loading resource",
        kind: "skill",
        label: resourcePath,
        title: skillName ? `${skillName}: ${resourcePath}` : resourcePath,
      };
    }
    return {
      verb: "Loaded skill",
      liveVerb: "Loading skill",
      kind: "skill",
      label: skillName,
      title: skillName || undefined,
    };
  }

  const subject = [args.path, args.pattern, args.name, args.query]
    .find((value): value is string => typeof value === "string" && value.length > 0) ?? "";
  const humanized = call.name.replaceAll("_", " ");
  const verb = humanized ? humanized[0].toUpperCase() + humanized.slice(1) : call.name;
  return {
    verb,
    liveVerb: verb,
    kind: "generic",
    label: subject,
    title: subject || undefined,
  };
}

function ToolInlineTarget({ desc, compact = false }: { desc: ToolDescription; compact?: boolean }) {
  if (desc.kind === "file") {
    if (!desc.filePath && !desc.label) return null;
    return (
      <span className="tool-target" title={desc.title}>
        {desc.filePath && <WorkspacePathIcon path={desc.filePath} size={compact ? 13 : 14} />}
        {desc.label && <span className="tool-file-name">{desc.label}</span>}
        {desc.range && <span className="tool-line-range">{desc.range}</span>}
        {desc.extraCount ? <span className="tool-extra-count">+{desc.extraCount} more</span> : null}
      </span>
    );
  }
  if (desc.kind === "command") {
    return (
      <span className="tool-target" title={desc.title}>
        {desc.label && <span className="tool-command">{desc.label}</span>}
        {!compact && <Terminal size={13} className="tool-command-icon" aria-hidden="true" />}
      </span>
    );
  }
  if (desc.kind === "skill") {
    if (!desc.label) return null;
    return (
      <span className="tool-target" title={desc.title}>
        <BookOpen size={compact ? 12 : 13} className="tool-command-icon" aria-hidden="true" />
        <span className="tool-subject">{desc.label}</span>
      </span>
    );
  }
  if (!desc.label) return null;
  return (
    <span className="tool-target" title={desc.title}>
      <span className="tool-subject">{desc.label}</span>
    </span>
  );
}

function getSearchSkillsMode(call: ToolCall, result?: Message): "hybrid" | "keyword" | null {
  if (call.name !== "search_skills" || !result?.content) return null;
  try {
    const parsed = JSON.parse(result.content) as { search_mode?: unknown } | null;
    if (parsed && (parsed.search_mode === "hybrid" || parsed.search_mode === "keyword")) {
      return parsed.search_mode;
    }
  } catch {
    // Ignore non-JSON tool results.
  }
  return null;
}

function ToolRow({ call, result, live, skipped }: ToolEntry & { live: boolean }) {
  const failed = isToolError(result);
  const running = live && !result && !skipped;
  const interrupted = !live && !result && !skipped;
  const desc = describeToolCall(call);
  const searchSkillsMode = !failed ? getSearchSkillsMode(call, result) : null;
  const rowClass = [
    "tool-trace",
    failed ? "failed" : "",
    skipped ? "skipped" : "",
    running ? "running" : "",
  ]
    .filter(Boolean)
    .join(" ");

  return (
    <details className={rowClass}>
      <summary>
        <span className="tool-verb">{running ? desc.liveVerb : desc.verb}</span>
        <ToolInlineTarget desc={desc} />
        <span className="tool-trailing">
          {searchSkillsMode && (
            <span className="tool-skill-mode-pill" data-mode={searchSkillsMode}>
              {searchSkillsMode === "hybrid" ? "Hybrid RRF" : "Keyword"}
            </span>
          )}
          {skipped ? (
            <span className="tool-outcome">Skipped</span>
          ) : failed ? (
            <span className="tool-outcome" aria-label="Failed">
              <CircleAlert size={13} aria-hidden="true" />
            </span>
          ) : running ? (
            <span className="tool-outcome" aria-label="Running">
              <LoaderCircle size={12} className="spin" aria-hidden="true" />
            </span>
          ) : interrupted ? (
            <span className="tool-outcome">Interrupted</span>
          ) : null}
          <ChevronRight size={12} className="detail-chevron tool-row-chevron" aria-hidden="true" />
        </span>
      </summary>
      <div className="tool-detail">
        <span className="eyebrow">Arguments</span>
        <pre>{JSON.stringify(call.arguments, null, 2)}</pre>
        <span className="eyebrow">{failed ? "Error" : "Result"}</span>
        <pre>
          {result
            ? (result.content || result.tool_result?.error || "")
            : skipped
              ? "Tool was not run."
              : live
                ? "Waiting for result…"
                : "No result received."}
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

const USER_MESSAGE_COLLAPSE_CHARS = 420;
const USER_MESSAGE_COLLAPSE_LINES = 7;

function looksCollapsible(content: string): boolean {
  return (
    content.length > USER_MESSAGE_COLLAPSE_CHARS ||
    content.split("\n").length > USER_MESSAGE_COLLAPSE_LINES
  );
}

function UserMessage({ content }: { content: string }) {
  const bodyRef = useRef<HTMLDivElement>(null);
  const bodyId = useId();
  const [expanded, setExpanded] = useState(false);
  const [overflows, setOverflows] = useState(() => looksCollapsible(content));

  useLayoutEffect(() => {
    if (expanded) return;
    const el = bodyRef.current;
    if (!el) return;

    const measure = () => {
      if (el.scrollHeight === 0 && el.clientHeight === 0) {
        setOverflows(looksCollapsible(content));
        return;
      }
      setOverflows(el.scrollHeight > el.clientHeight + 2);
    };

    measure();
    if (typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(measure);
    observer.observe(el);
    return () => observer.disconnect();
  }, [content, expanded]);

  const collapsed = !expanded && overflows;

  return (
    <div
      className="user-message"
      data-collapsible={overflows || undefined}
      data-collapsed={collapsed || undefined}
    >
      <div
        id={bodyId}
        ref={bodyRef}
        className="user-message-body"
        data-clamped={!expanded || undefined}
        data-faded={collapsed || undefined}
      >
        {content}
      </div>
      {overflows && (
        <div className="user-message-actions">
          <button
            type="button"
            className="user-message-toggle"
            aria-expanded={expanded}
            aria-controls={bodyId}
            onClick={() => setExpanded((current) => !current)}
          >
            {expanded ? "Show less" : "Show full message"}
          </button>
        </div>
      )}
    </div>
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
  const resultByCallId = new Map<string, Message>();
  for (const result of results) {
    const id = result.tool_result?.tool_call_id;
    if (id && !resultByCallId.has(id)) resultByCallId.set(id, result);
  }
  const [activityOpen, setActivityOpen] = useState<boolean | null>(null);
  const isOpen = activityOpen ?? Boolean(run);
  const activityId = useId();
  const last = messages.at(-1);
  const answer = last?.role === "assistant" && last.content && !last.stop_reason
    && !last.tool_calls?.length && !last.skipped_tool_calls?.length ? last : undefined;
  const hasActivity = messages.some((m) => m.role === "tool" ||
    (m.role === "assistant" && (m !== answer || Boolean(m.thinking))));
  const timedOut = messages.some((m) => m.stop_reason === "run_timeout");
  const compaction = messages.some((m) => m.stop_reason === "compaction_required" && m.compaction_preview_status !== "completed");
  const budget = messages.some((m) => m.stop_reason === "budget_exhausted");
  const [copied, setCopied] = useState(false);
  const text = messages
    .filter((m) => m.role === "assistant" && m.content && m.stop_reason !== "compaction_required")
    .map((m) => m.content)
    .join("\n\n");

  const entries: ToolEntry[] = [];
  for (const message of messages) {
    if (message.role === "assistant") {
      for (const call of message.tool_calls ?? []) {
        entries.push({ call, result: resultByCallId.get(call.id), skipped: false });
      }
      for (const call of message.skipped_tool_calls ?? []) {
        entries.push({ call, result: resultByCallId.get(call.id), skipped: true });
      }
    }
  }
  const errorCount = entries.filter((entry) => isToolError(entry.result)).length;
  const failed = errorCount > 0 || results.some((m) => isToolError(m));
  // Only advertise a tool as running while it really has no result.
  const activeEntry = run?.phase === "tool"
    ? entries.find((entry) => !entry.result && !entry.skipped)
    : undefined;
  const activeDesc = activeEntry ? describeToolCall(activeEntry.call) : undefined;
  const liveLabel = run
    ? run.phase === "streaming"
      ? "Writing response"
      : run.phase === "compacting"
        ? "Compacting context"
        : "Thinking"
    : undefined;
  const source = messages.findLast((message) => message.role === "assistant" && message.provider && message.model);

  return (
    <section className="assistant-turn">
      <div className="assistant-label" data-working={Boolean(run)}>
        <MascotAvatar phase={run?.phase} />
        <span>Vire</span>
        {run && <RunTimer startedAt={run.startedAt} />}
      </div>
      <div className="assistant-body">
        {(hasActivity || run) && (
          <div className="turn-activity">
            <button
              className="activity-summary"
              type="button"
              data-live={Boolean(run) || undefined}
              aria-expanded={isOpen}
              aria-controls={activityId}
              onClick={() => setActivityOpen(!isOpen)}
            >
              {run && <span className="activity-orb" aria-hidden="true" />}
              <span className="activity-summary-label" aria-live="polite">
                {activeDesc ? (
                  <>
                    <span className="activity-summary-verb">{activeDesc.liveVerb}</span>
                    <ToolInlineTarget desc={activeDesc} compact />
                  </>
                ) : (
                  <span className="activity-summary-verb">
                    {liveLabel ?? (entries.length ? "Activity" : "Thought")}
                  </span>
                )}
              </span>
              {(entries.length > 0 || errorCount > 0) && (
                <span className="activity-meta">
                  {entries.length > 0 && `${entries.length} ${entries.length === 1 ? "step" : "steps"}`}
                  {errorCount > 0 && (
                    <>
                      {entries.length > 0 ? " · " : ""}
                      <span className="activity-meta-error">{errorCount} failed</span>
                    </>
                  )}
                </span>
              )}
              <ChevronRight size={13} className="detail-chevron" aria-hidden="true" />
            </button>
            <div id={activityId} className="activity-timeline" hidden={!isOpen}>
              {messages
                .filter((m) => m.role === "assistant" && m !== answer)
                .flatMap((message) => {
                  const nodes: ReactNode[] = [];
                  if (message.thinking) {
                    nodes.push(
                      <ThinkingTrace key={`${message.id}-thinking`} text={message.thinking} />,
                    );
                  }
                  if (
                    message.content &&
                    (message.stop_reason !== "compaction_required" || !message.compaction_preview)
                  ) {
                    nodes.push(
                      <div
                        key={`${message.id}-content`}
                        className={message.stop_reason ? "run-notice" : "response-text activity-note"}
                      >
                        {message.stop_reason && <Timer size={15} />}
                        <Markdown source={message.content} />
                      </div>,
                    );
                  }
                  if (message.compaction_preview) {
                    nodes.push(
                      <details key={`${message.id}-compaction`} className="tool-trace tool-trace-compaction">
                        <summary>
                          <Timer size={13} className="tool-command-icon" aria-hidden="true" />
                          <span className="tool-verb">
                            {message.compaction_preview_status === "completed"
                              ? "Compacted context"
                              : "Compaction preview"}
                          </span>
                          <span className="tool-trailing">
                            <span className="tool-outcome">
                              {message.compaction_preview_status === "completed" ? (
                                <Check size={13} aria-label="Completed" />
                              ) : (
                                <CircleAlert size={13} aria-label="Preview" />
                              )}
                            </span>
                            <ChevronRight size={12} className="detail-chevron tool-row-chevron" aria-hidden="true" />
                          </span>
                        </summary>
                        <div className="tool-detail">
                          {message.compaction_preview_status === "completed" && (
                            <p className="tool-detail-note">
                              The harness uses this summary for subsequent model calls.
                            </p>
                          )}
                          <pre>{message.compaction_preview}</pre>
                        </div>
                      </details>,
                    );
                  }
                  for (const [index, call] of (message.tool_calls ?? []).entries()) {
                    nodes.push(
                      <ToolRow
                        key={`${message.id}-call-${call.id}-${index}`}
                        call={call}
                        result={resultByCallId.get(call.id)}
                        skipped={false}
                        live={Boolean(run)}
                      />,
                    );
                  }
                  for (const [index, call] of (message.skipped_tool_calls ?? []).entries()) {
                    nodes.push(
                      <ToolRow
                        key={`${message.id}-skipped-${call.id}-${index}`}
                        call={call}
                        result={resultByCallId.get(call.id)}
                        skipped
                        live={Boolean(run)}
                      />,
                    );
                  }
                  return nodes;
                })}
              {run?.thinking ? (
                <ThinkingTrace text={run.thinking} live />
              ) : (
                run &&
                (run.phase !== "tool" || !entries.length) && (
                  <div className="live-activity" role="status">
                    <span className="activity-orb" aria-hidden="true" />
                    <span>
                      {run.phase === "compacting"
                        ? "Compacting context"
                        : run.phase === "tool"
                          ? "Exploring workspace"
                          : run.phase === "streaming"
                            ? "Writing response"
                            : "Waiting for model"}
                    </span>
                    <span className="animated-dots">…</span>
                  </div>
                )
              )}
              {answer?.thinking && <ThinkingTrace text={answer.thinking} />}
            </div>
          </div>
        )}
        {answer && <div className="response-text final-response"><Markdown source={answer.content} /></div>}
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
        {live && <span className="activity-orb" aria-hidden="true" />}
        <span>{live ? "Thinking" : "Thought"}</span>
        <ChevronRight size={12} className="thinking-chevron" aria-hidden="true" />
      </summary>
      <p className="thinking-body">{text}</p>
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
                <UserMessage content={turn.message.content} />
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
