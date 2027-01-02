import { ShieldCheck } from "lucide-react";
import type { ToolApprovalDecision } from "../../api/types";
import type { ToolApprovalPrompt } from "../../hooks/useToolApprovals";

export function ToolApprovalCard({ prompt, onDecision }: {
  prompt: ToolApprovalPrompt;
  onDecision: (decision: ToolApprovalDecision) => void;
}) {
  const pending = prompt.status === "pending";
  return (
    <section className="tool-approval-card" aria-label="Tool approval">
      <h3 role="status"><ShieldCheck size={16} aria-hidden="true" /> Tool approval required for <code>{prompt.name}</code></h3>
      <pre tabIndex={0} aria-label="Tool arguments">{JSON.stringify(prompt.arguments, null, 2)}</pre>
      {prompt.error && <p role="alert" className="field-error">{prompt.error}</p>}
      <div className="tool-approval-actions">
        <span role="status">
          {prompt.status === "submitting" ? "Sending decision…" : prompt.status === "submitted" ? "Waiting for the run…" : ""}
        </span>
        <button type="button" className="secondary-button" disabled={!pending} onClick={() => onDecision("deny")}>
          Deny
        </button>
        <button type="button" className="primary-button" disabled={!pending} onClick={() => onDecision("approve")}>
          Approve once
        </button>
      </div>
    </section>
  );
}
