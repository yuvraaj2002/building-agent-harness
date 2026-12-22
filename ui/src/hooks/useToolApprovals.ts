import { useCallback, useRef, useState } from "react";
import { postToolApprovalDecision } from "../api/client";
import type { SseEvent, ToolApprovalDecision } from "../api/types";

export interface ToolApprovalPrompt {
  id: string;
  runId: string;
  name: string;
  arguments: Record<string, unknown>;
  status: "pending" | "submitting" | "submitted" | "unavailable";
  error?: string;
}

export function useToolApprovals() {
  // The backend emits one live approval at a time per run; chats can run concurrently.
  const live = useRef(new Map<string, ToolApprovalPrompt>());
  const [approvals, setApprovals] = useState<ReadonlyMap<string, ToolApprovalPrompt>>(() => new Map());

  const setApproval = useCallback((sid: string, prompt: ToolApprovalPrompt) => {
    live.current.set(sid, prompt);
    setApprovals(new Map(live.current));
  }, []);

  const clearApproval = useCallback((sid: string) => {
    if (live.current.delete(sid)) setApprovals(new Map(live.current));
  }, []);

  const applyApprovalEvent = useCallback((sid: string, runId: string | undefined, { event, data }: SseEvent) => {
    if (!runId || data?.session_id !== sid || data.run_id !== runId || typeof data.approval_id !== "string") return;
    const current = live.current.get(sid);
    if (event === "tool_approval_resolved") {
      if (current?.runId === runId && current.id === data.approval_id) clearApproval(sid);
    } else if (event === "tool_approval_requested" && current?.id !== data.approval_id
      && typeof data.name === "string" && data.arguments && typeof data.arguments === "object"
      && !Array.isArray(data.arguments)) {
      setApproval(sid, {
        id: data.approval_id,
        runId,
        name: data.name,
        arguments: data.arguments as Record<string, unknown>,
        status: "pending",
      });
    }
  }, [clearApproval, setApproval]);

  async function decideApproval(sid: string, runId: string, id: string, decision: ToolApprovalDecision) {
    const current = live.current.get(sid);
    if (current?.id !== id || current.runId !== runId || current.status !== "pending") return;
    const submitting: ToolApprovalPrompt = { ...current, status: "submitting", error: undefined };
    setApproval(sid, submitting);
    try {
      const result = await postToolApprovalDecision(sid, runId, id, decision);
      // Resolution or stream shutdown can arrive before the decision POST returns.
      if (live.current.get(sid) !== submitting) return;
      setApproval(sid, result === "accepted"
        ? { ...submitting, status: "submitted" }
        : { ...submitting, status: "unavailable", error: "This approval is no longer pending." });
    } catch (cause) {
      if (live.current.get(sid) !== submitting) return;
      const detail = cause instanceof Error ? cause.message : String(cause);
      setApproval(sid, { ...current, error: `Could not confirm your decision: ${detail}` });
    }
  }

  return { approvals, applyApprovalEvent, clearApproval, decideApproval };
}
