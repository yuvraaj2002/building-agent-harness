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
  title: string;
  provider: string | null;
  id: string;
  messages: ApiMessage[];
  created_at: string;
  updated_at: string;
  model: string | null;
  workspace: string | null;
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
    text: string;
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
  | "tool_approval_requested"
  | "tool_approval_resolved"
  | "assistant"
  | "done"
  | "error";

export interface SseEvent {
  event: SseEventName | string;
  data: Record<string, unknown>;
}

export type ToolApprovalDecision = "approve" | "deny";

export type SkillScope = "workspace" | "user";

export type SkillSource = "agents" | "claude" | "codex";

export type SkillSearchMode = "hybrid" | "keyword";

export interface SkillSearchStatus {
  search_mode: SkillSearchMode;
  model_id: string;
  fastembed_available: boolean;
  total_model_invocable: number;
  indexed_count: number;
  pending_count: number;
  catalog_count: number;
  omitted_count: number;
}

export interface DisabledSkillRef {
  name: string;
  scope: SkillScope;
  source: SkillSource;
}

export interface WorkspaceSettings {
  disabled_tools: string[];
  tool_approval: {
    mode: "never" | "always" | "selected";
    tools: string[];
  };
  agent: {
    max_steps: number;
    max_run_seconds: number;
  };
  compaction_threshold_ratio?: number;
  tail_preservation_ratio?: number;
  max_tool_output_chars?: number;
  hot_tail_messages?: number;
  skill_sources?: SkillSource[];
  disabled_skills?: DisabledSkillRef[];
  skill_search_mode?: SkillSearchMode | null;
  max_skill_description_chars?: number;
  max_skill_catalog_chars?: number;
  trust_workspace_skills?: boolean | null;
}

export interface WorkspaceTrustSkill {
  name: string;
  description: string;
  source: SkillSource;
  overrides_user_skill: boolean;
  risk_level?: "low" | "medium" | "high";
  risk_findings?: string[];
  content_sha256?: string | null;
}

export interface WorkspaceSkillsTrustResponse {
  trust_workspace_skills: boolean | null;
  workspace_skills: WorkspaceTrustSkill[];
}

export interface RegisteredWorkspace {
  id: string;
  path: string;
  git_available: boolean;
  is_git_repo: boolean;
  branch: string | null;
  settings: WorkspaceSettings;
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

export interface SessionSettings {
  provider?: import("../config").ProviderId;
  model?: string;
  agent?: Partial<WorkspaceSettings["agent"]>;
  disabled_tools?: string[];
  tool_approval?: WorkspaceSettings["tool_approval"];
  compaction_threshold_ratio?: number | null;
  tail_preservation_ratio?: number | null;
  max_tool_output_chars?: number | null;
  hot_tail_messages?: number | null;
  skill_sources?: SkillSource[] | null;
  disabled_skills?: DisabledSkillRef[] | null;
  skill_search_mode?: SkillSearchMode | null;
  max_skill_description_chars?: number | null;
  max_skill_catalog_chars?: number | null;
}
export interface WorkspaceSummary { id: string; path: string }
export interface SessionSummary { id: string; title: string; created_at: string; updated_at: string }
export interface SessionPage { items: SessionSummary[]; next_cursor: string | null }

export type EditorTarget = "finder" | "vscode" | "cursor" | "zed" | "windsurf";

export interface EditorOption {
  id: Exclude<EditorTarget, "finder">;
  label: string;
}

export interface WorkspaceGitStatus {
  is_git_repo: boolean;
  branch: string | null;
  detached: boolean;
  upstream: string | null;
  branches: string[];
  ahead: number;
  behind: number;
  changed_files: number;
  insertions: number;
  deletions: number;
  has_uncommitted_changes: boolean;
}

export interface WorkspaceInspectorResponse {
  machine_name: string;
  workspace_path: string;
  editors: EditorOption[];
  git: WorkspaceGitStatus;
}

export interface CommitPushResponse {
  committed: boolean;
  pushed: boolean;
  commit_sha: string | null;
  branch: string | null;
  error: string | null;
  git: WorkspaceGitStatus;
}
