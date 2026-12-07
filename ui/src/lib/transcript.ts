import type { Message } from "../types";

export type Turn =
  | { kind: "user"; key: string; message: Message }
  | { kind: "notice"; key: string; message: Message }
  | { kind: "run"; key: string; messages: Message[] };

export function groupTurns(messages: Message[]): Turn[] {
  const turns: Turn[] = [];
  for (const message of messages) {
    if (message.role === "user") {
      turns.push({ kind: "user", key: message.id, message });
    } else if (message.role === "system") {
      turns.push({ kind: "notice", key: message.id, message });
    } else {
      const last = turns[turns.length - 1];
      if (last?.kind === "run") last.messages.push(message);
      else turns.push({ kind: "run", key: message.id, messages: [message] });
    }
  }
  return turns;
}

export function toJsonText(value: unknown): string {
  return JSON.stringify(value, null, 2) ?? String(value);
}

export function formatDuration(ms: number): string {
  if (ms < 1000) return `${Math.max(0, Math.round(ms))} ms`;
  return `${(ms / 1000).toFixed(ms < 10_000 ? 1 : 0)} s`;
}

export function relativeTime(ts: number, now = Date.now()): string {
  const diff = Math.max(0, now - ts);
  const minute = 60_000;
  if (diff < minute) return "just now";
  if (diff < 60 * minute) return `${Math.floor(diff / minute)}m ago`;
  if (diff < 24 * 60 * minute)
    return `${Math.floor(diff / (60 * minute))}h ago`;
  return `${Math.floor(diff / (24 * 60 * minute))}d ago`;
}
