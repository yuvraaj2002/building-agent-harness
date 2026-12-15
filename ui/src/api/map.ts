import { uid } from "../config";
import type { Message, Session, ToolCall, ToolResult } from "../types";
import type { ApiMessage, ApiSession } from "./types";

function parseTime(iso: string): number {
  const ms = Date.parse(iso);
  return Number.isFinite(ms) ? ms : Date.now();
}

/** Drop hidden reasoning that leaked into assistant content. */
export function stripLeakedThinking(content: string): string {
  const lower = content.toLowerCase();
  const marker = "</think>";
  const idx = lower.lastIndexOf(marker);
  if (idx >= 0) return content.slice(idx + marker.length).trim();
  return content.replace(/<think>[\s\S]*?<\/think>/gi, "").trim();
}

function deriveTitle(messages: Message[]): string {
  const firstUser = messages.find((m) => m.role === "user");
  if (!firstUser?.content.trim()) return "New session";
  const line = firstUser.content.replace(/\s+/g, " ").trim();
  return line.length > 44 ? `${line.slice(0, 43).trimEnd()}…` : line;
}

/** Pair tool messages with the preceding assistant tool_calls (API has no tool_call_id on tool rows). */
export function mapApiMessages(apiMessages: ApiMessage[]): Message[] {
  const out: Message[] = [];
  let pending: ToolCall[] = [];
  let pendingIdx = 0;
  let turnStart = NaN;

  apiMessages.forEach((m, index) => {
    if (m.role === "user") turnStart = Date.parse(m.created_at);
    const created_at = parseTime(m.created_at);
    const id = `m_${index}_${created_at}`;

    if (m.role === "assistant") {
      const tool_calls = m.tool_calls ?? [];
      const elapsed = Date.parse(m.created_at) - turnStart;
      pending = tool_calls;
      pendingIdx = 0;
      out.push({
        id,
        role: "assistant",
        duration_ms: elapsed > 0 ? elapsed : undefined,
        provider: m.provider,
        model: m.model,
        content: stripLeakedThinking(m.content ?? ""),
        tool_calls: tool_calls.length ? tool_calls : undefined,
        skipped_tool_calls: m.skipped_tool_calls,
        stop_reason: m.stop_reason,
        compaction_preview: m.compaction_preview,
        compaction_preview_status: m.compaction_preview_status,
        steps_used: m.steps_used,
        usage: m.usage,
        run_usage: m.run_usage,
        created_at,
      });
      return;
    }

    if (m.role === "tool") {
      const call = pending[pendingIdx];
      pendingIdx += 1;
      const tool_call_id = call?.id ?? `tool_${index}`;
      let result: unknown = m.content;
      try {
        result = JSON.parse(m.content);
      } catch {
        /* keep string */
      }
      const tool_result: ToolResult = {
        tool_call_id,
        result,
        error: m.stop_reason === "run_timeout" ? m.content : undefined,
      };
      out.push({
        id,
        role: "tool",
        content: m.content ?? "",
        tool_result,
        created_at,
      });
      return;
    }

    out.push({
      id,
      role: m.role,
      content: m.content ?? "",
      created_at,
    });
  });

  return out;
}

export function mapApiSession(api: ApiSession, titleHint?: string): Session {
  const messages = mapApiMessages(api.messages ?? []);
  return {
    id: api.id,
    title: titleHint ?? deriveTitle(messages),
    provider: api.provider,
    model: api.model?.trim() || "LiquidAI/lfm2.5-1.2b-instruct:latest",
    messages,
    workspace: api.workspace ?? undefined,
    source_repo: api.source_repo ?? undefined,
    baseline_sha: api.baseline_sha ?? undefined,
    context: api.context,
    input_tokens: api.input_tokens,
    output_tokens: api.output_tokens,
    total_tokens: api.total_tokens,
    updated_at: parseTime(api.updated_at),
  };
}

export function optimisticUserMessage(content: string): Message {
  return {
    id: uid("u"),
    role: "user",
    content,
    created_at: Date.now(),
  };
}
