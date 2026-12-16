import type { ContextSnapshot, TokenUsage } from "../types";

/** Wire shapes from the backend's OpenAPI schema (Python Session / Message). */

export type ApiRole = "system" | "user" | "assistant" | "tool";

export interface ApiToolCall {
  id: string;
  name: string;
  arguments: Record<string, unknown>;
}

export interface ApiMessage {
  provider?: string | null;
  model?: string | null;
  role: ApiRole;
  content: string;
  name?: string | null;
  tool_calls?: ApiToolCall[];
  skipped_tool_calls?: ApiToolCall[];
  stop_reason?: string | null;
  compaction_preview?: string | null;
  compaction_preview_status?: "completed" | "failed" | null;
  steps_used?: number | null;
  usage?: TokenUsage | null;
  run_usage?: TokenUsage | null;
  created_at: string;
}

export interface ApiSession {
  provider: string;
  id: string;
  messages: ApiMessage[];
  created_at: string;
  updated_at: string;
  model: string | null;
  workspace: string | null;
  source_repo: string | null;
  baseline_sha: string | null;
  context?: ContextSnapshot | null;
  input_tokens: number;
  output_tokens: number;
  total_tokens: number;
}

export interface CompactSessionResponse {
  success: true;
  before: ContextSnapshot;
  after: ContextSnapshot;
  summary: {
    summarized_through_message_index: number;
    current_objective: string | null;
    success_criteria: string[];
    constraints: string[];
    decisions: string[];
    relevant_facts: string[];
    unresolved_questions: string[];
    pending_actions: string[];
    workspace_or_tool_state: string[];
  };
  session: ApiSession;
}

export type SseEventName =
  | "context_updated"
  | "compaction_required"
  | "compaction_started"
  | "compaction_completed"
  | "compaction_failed"
  | "run_started"
  | "user_message"
  | "budget_exhausted"
  | "run_timeout"
  | "thinking"
  | "tool_call"
  | "tool_result"
  | "assistant"
  | "done"
  | "error";

export interface SseEvent {
  event: SseEventName | string;
  data: Record<string, unknown>;
}

export interface ModelContext {
  model: string;
  active_context_length: number | null;
  model_context_length: number | null;
  status: "loaded" | "not_loaded" | "unavailable";
}

export interface SessionContextResponse {
  context_window: number | null;
  cumulative_input_tokens: number;
  cumulative_output_tokens: number;
  model: string;
  compaction_suggested: boolean | null;
}
