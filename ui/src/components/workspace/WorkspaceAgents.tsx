import { useEffect, useRef } from "react";
import { X } from "lucide-react";
import { MascotFace } from "../common/HarnessMascot";
import "../../styles/workspaceAgents.css";

type AgentStatus = "running" | "in progress" | "idle";
interface PreviewAgent {
  name: string;
  role: string;
  status: AgentStatus;
  portrait: "glasses" | "cap" | "wink";
}

// Design examples until workspace agent events are connected.
const previewAgents: PreviewAgent[] = [
  { name: "Code explorer", role: "Maps the repository and traces code paths.", status: "running", portrait: "glasses" },
  { name: "Test reviewer", role: "Checks coverage and identifies edge cases.", status: "in progress", portrait: "cap" },
  { name: "Documentation", role: "Updates project documentation.", status: "idle", portrait: "wink" },
];

function AgentPortrait({ variant }: { variant: PreviewAgent["portrait"] }) {
  const reaction = variant === "glasses" ? "surprised" : variant === "cap" ? "delighted" : "wink";
  return (
    <span className="agent-portrait" data-variant={variant} aria-hidden="true">
      <span className="harness-mascot" data-phase="idle" data-reaction={reaction}>
        <MascotFace />
      </span>
      {variant === "glasses" && <svg className="agent-accessory" viewBox="0 0 48 48" fill="none">
        <g stroke="#eac589" strokeWidth="1.5" strokeLinejoin="round">
          <rect x="11" y="19" width="10" height="8" rx="3" />
          <rect x="25" y="19" width="10" height="8" rx="3" />
          <path d="M21 22h4" />
        </g>
      </svg>}
      {variant === "cap" && <svg className="agent-accessory" viewBox="0 0 48 48" fill="none">
        <g fill="#626aa7" stroke="#393e70" strokeWidth="1">
          <path d="M13 13l3-7 15-2 5 9z" /><path d="M10 14q14-5 29-2l-2 3-26 2z" />
        </g>
      </svg>}
    </span>
  );
}

export function WorkspaceAgents({ workspace, onClose }: {
  workspace: string;
  onClose: () => void;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const element = dialog.current;
    element?.showModal();
    return () => element?.close();
  }, []);

  return (
    <dialog ref={dialog} className="workspace-agents-dialog" aria-labelledby="workspace-agents-title"
      onCancel={event => { event.preventDefault(); onClose(); }}
      onClick={event => { if (event.target === event.currentTarget) onClose(); }}>
      <div className="agent-panel">
        <header>
          <div>
            <span className="agent-eyebrow">Workspace</span>
            <h2 id="workspace-agents-title">Subagents</h2>
            <p title={workspace}>{workspace.split("/").filter(Boolean).at(-1) ?? workspace}</p>
          </div>
          <button className="icon-button" title="Close agents" aria-label="Close agents" onClick={onClose}><X size={17} /></button>
        </header>
        <div className="agent-panel-content">
          <p className="agent-notice">Design preview · Example agents and statuses</p>
          <ul>{previewAgents.map(agent => <li key={agent.name}>
            <AgentPortrait variant={agent.portrait} />
            <div className="agent-details">
              <div className="agent-name-row">
                <strong>{agent.name}</strong>
                <span className="agent-status" data-status={agent.status}><i />{agent.status}</span>
              </div>
              <p>{agent.role}</p>
            </div>
          </li>)}</ul>
        </div>
      </div>
    </dialog>
  );
}
