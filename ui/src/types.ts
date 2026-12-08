// Mirrors the Python contracts in src/harness/types so the UI can later
// consume real sessions without reshaping them.

export type Role = "system" | "user" | "assistant" | "tool";

export interface ToolCall {
  id: string;
  name: string;
  arguments: Record<string, unknown>;
}

export interface ToolResult {
  tool_call_id: string;
  result?: unknown;
  error?: string;
  error_code?: string | null;
}

export interface TokenUsage {
  input_tokens: number | null;
  output_tokens: number | null;
  total_tokens: number | null;
  complete: boolean;
  partial: boolean;
}

export interface Message {
  id: string;
  role: Role;
  content: string;
  tool_calls?: ToolCall[];
  skipped_tool_calls?: ToolCall[];
  stop_reason?: string | null;
  steps_used?: number | null;
  usage?: TokenUsage | null;
  run_usage?: TokenUsage | null;
  tool_result?: ToolResult;
  /** Model thinking for this assistant turn (UI-only; not in API Session yet). */
  thinking?: string;
  created_at: number;
  duration_ms?: number;
  streaming?: boolean;
}

export interface Session {
  id: string;
  title: string;
  model: string;
  workspace?: string;
  source_repo?: string;
  baseline_sha?: string;
  input_tokens: number;
  output_tokens: number;
  total_tokens: number;
  messages: Message[];
  updated_at: number;
}

export type RunPhase = "thinking" | "tool" | "streaming";

export interface RunState {
  phase: RunPhase;
  step: number;
  /** Live model thinking text streamed via SSE deltas. */
  thinking?: string;
}
