import { useEffect, useRef } from "react";
import { Folder, X } from "lucide-react";
import { repoName } from "../config";
import { WorkspaceSettingsPanel } from "./WorkspaceSettingsPanel";
import "../styles/settings.css";

export function WorkspaceSettingsDialog({ workspacePath, workspaceId, onRegister, onClose, sessionId, sessionTitle, running }: {
  workspacePath: string;
  sessionId?: string;
  sessionTitle?: string;
  running?: boolean;
  workspaceId?: string;
  onRegister: (path: string, id: string) => void;
  onClose: () => void;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const element = dialog.current;
    element?.showModal();
    return () => element?.close();
  }, []);

  return (
    <dialog ref={dialog} className="workspace-settings-dialog" aria-label={sessionId ? `Session settings: ${sessionTitle}` : `Workspace settings: ${repoName(workspacePath)}`}
      onCancel={event => { event.preventDefault(); onClose(); }}
      >
      <div className="dialog-heading">
        <div>
          <span className="workspace-settings-eyebrow"><Folder size={14} />{sessionId ? "Session settings" : "Workspace settings"}</span>
          <h2>{sessionTitle ?? repoName(workspacePath)}</h2>
          <p className="workspace-settings-path" title={workspacePath}>{workspacePath}</p>
        </div>
        <button type="button" className="icon-button" aria-label="Close workspace settings" onClick={onClose}><X size={18} /></button>
      </div>
      <WorkspaceSettingsPanel key={workspacePath} workspacePath={workspacePath}
        workspaceId={workspaceId} onRegister={onRegister} sessionId={sessionId} running={running} />
    </dialog>
  );
}
