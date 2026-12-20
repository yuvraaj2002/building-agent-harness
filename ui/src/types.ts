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
  provider?: string | null;
  model?: string | null;
  id: string;
  role: Role;
  content: string;
  tool_calls?: ToolCall[];
  skipped_tool_calls?: ToolCall[];
  stop_reason?: string | null;
  compaction_preview?: string | null;
  compaction_preview_status?: "completed" | "failed" | null;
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

export interface ContextSnapshot {
  model: string;
  context_window: number;
  requested_context_window: number;
  input_tokens: number;
  output_tokens: number;
  used_tokens: number;
  occupancy_percent: number;
  reserved_output: number;
  threshold_tokens: number;
  max_input_tokens: number;
  measurement: "preflight" | "last_call";
  count_source?: string;
  last_turn_total_tokens?: number | null;
  request_fingerprint?: string | null;
  compaction_required: boolean;
  reason: "occupancy_threshold" | "input_budget_exceeded" | null;
}

export interface Session {
  provider: string;
  id: string;
  title: string;
  model: string;
  workspace?: string;
  context?: ContextSnapshot | null;
  input_tokens: number;
  output_tokens: number;
  total_tokens: number;
  messages: Message[];
  updated_at: number;
}

export type RunPhase = "thinking" | "tool" | "streaming" | "compacting";

export interface RunState {
  runId?: string;
  startedAt: number;
  phase: RunPhase;
  step: number;
  /** Live model thinking text streamed via SSE deltas. */
  thinking?: string;
}
