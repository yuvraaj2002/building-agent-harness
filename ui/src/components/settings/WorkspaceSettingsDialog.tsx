import { useEffect, useRef, useState } from "react";
import { Folder, Layers, Maximize2, Minimize2, X } from "lucide-react";
import { repoName } from "../../config";
import { WorkspaceSettingsPanel, type WorkspaceSettingsSection } from "./WorkspaceSettingsPanel";
import "../../styles/settings.css";

export function WorkspaceSettingsDialog({ workspacePath, workspaceId, onRegister, onClose, sessionId, sessionTitle, running, section }: {
  workspacePath: string;
  sessionId?: string;
  sessionTitle?: string;
  running?: boolean;
  section?: WorkspaceSettingsSection;
  workspaceId?: string;
  onRegister: (path: string, id: string) => void;
  onClose: () => void;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [expanded, setExpanded] = useState(false);

  useEffect(() => {
    const element = dialog.current;
    element?.showModal();
    return () => element?.close();
  }, []);

  useEffect(() => {
    setExpanded(false);
  }, [workspacePath, sessionId, section]);

  const handleClose = () => {
    setExpanded(false);
    onClose();
  };

  return (
    <dialog
      ref={dialog}
      className={`workspace-settings-dialog${expanded ? " is-expanded" : ""}`}
      aria-label={sessionId ? `Session settings: ${sessionTitle}` : `Workspace settings: ${repoName(workspacePath)}`}
      onCancel={event => {
        event.preventDefault();
        if (expanded) {
          setExpanded(false);
        } else {
          handleClose();
        }
      }}
      onClick={event => { if (event.target === dialog.current) handleClose(); }}
    >
      <header className="workspace-dialog-header">
        <div className="workspace-dialog-header-top">
          <span className="workspace-scope-badge" data-scope={sessionId ? "session" : "workspace"}>
            {sessionId ? <Layers size={12} aria-hidden="true" /> : <Folder size={12} aria-hidden="true" />}
            {sessionId ? "Session Overrides" : "Workspace Defaults"}
          </span>
          <div className="workspace-settings-header-actions">
            <button
              type="button"
              className="icon-button workspace-dialog-expand"
              aria-label={expanded ? "Restore settings size" : "Expand settings"}
              aria-pressed={expanded}
              title={expanded ? "Restore settings size (Esc)" : "Expand settings"}
              onClick={() => setExpanded(value => !value)}
            >
              {expanded ? <Minimize2 size={16} /> : <Maximize2 size={16} />}
            </button>
            <button
              type="button"
              className="icon-button workspace-dialog-close"
              aria-label="Close workspace settings"
              title="Close workspace settings"
              onClick={handleClose}
            >
              <X size={16} />
            </button>
          </div>
        </div>
        <h2 className="workspace-dialog-title">{sessionTitle ?? repoName(workspacePath)}</h2>
        <div className="workspace-settings-path" title={workspacePath}>
          <Folder size={12} aria-hidden="true" />
          <span>{workspacePath}</span>
        </div>
      </header>
      <div className="workspace-dialog-body">
        <WorkspaceSettingsPanel
          key={workspacePath}
          workspacePath={workspacePath}
          workspaceId={workspaceId}
          onRegister={onRegister}
          sessionId={sessionId}
          running={running}
          section={section}
        />
      </div>
    </dialog>
  );
}
