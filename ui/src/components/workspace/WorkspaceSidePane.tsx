import { useLayoutEffect, useMemo, useRef, useState } from "react";
import {
  Bot,
  FileText,
  Gauge,
  Maximize2,
  Minimize2,
  Search,
  ShieldCheck,
  SlidersHorizontal,
  Sparkles,
  SquareTerminal,
  X,
} from "lucide-react";
import type { WorkspaceSettingsSection } from "../settings/WorkspaceSettingsPanel";

interface Props {
  onOpenFiles: () => void;
  onOpenTerminal: () => void;
  onOpenAgents: () => void;
  onOpenSettings: (section: WorkspaceSettingsSection) => void;
  onClose: () => void;
}

interface SidePaneAction {
  id: string;
  group: "workspace" | "session";
  label: string;
  keywords: string;
  icon: typeof FileText;
  onSelect: () => void;
}

export function WorkspaceSidePane({
  onOpenFiles,
  onOpenTerminal,
  onOpenAgents,
  onOpenSettings,
  onClose,
}: Props) {
  const [expanded, setExpanded] = useState(false);
  const [query, setQuery] = useState("");
  const dialog = useRef<HTMLDialogElement>(null);
  const searchInput = useRef<HTMLInputElement>(null);

  useLayoutEffect(() => {
    const panel = dialog.current;
    if (!panel) return;
    panel.close();
    if (expanded) panel.showModal();
    else panel.show();
    searchInput.current?.focus();
  }, [expanded]);

  const actions = useMemo<SidePaneAction[]>(
    () => [
      {
        id: "files",
        group: "workspace",
        label: "Open File",
        keywords: "open file files browser editor changes diff",
        icon: FileText,
        onSelect: () => {
          dialog.current?.close();
          onOpenFiles();
        },
      },
      {
        id: "terminal",
        group: "workspace",
        label: "Terminal",
        keywords: "terminal shell console command",
        icon: SquareTerminal,
        onSelect: () => {
          dialog.current?.close();
          onOpenTerminal();
        },
      },
      {
        id: "agents",
        group: "workspace",
        label: "Agents",
        keywords: "agents subagents workspace bots",
        icon: Bot,
        onSelect: onOpenAgents,
      },
      {
        id: "limits",
        group: "session",
        label: "Run Limits",
        keywords: "run limits max steps time timeout",
        icon: Gauge,
        onSelect: () => onOpenSettings("limits"),
      },
      {
        id: "context",
        group: "session",
        label: "Context & Compaction",
        keywords: "context compaction threshold tail output hot",
        icon: SlidersHorizontal,
        onSelect: () => onOpenSettings("context"),
      },
      {
        id: "tools",
        group: "session",
        label: "Tools & Approvals",
        keywords: "tools approvals permissions auto run",
        icon: ShieldCheck,
        onSelect: () => onOpenSettings("tools"),
      },
      {
        id: "skills",
        group: "session",
        label: "Skills",
        keywords: "skills discovery agents claude codex",
        icon: Sparkles,
        onSelect: () => onOpenSettings("skills"),
      },
    ],
    [onOpenFiles, onOpenTerminal, onOpenAgents, onOpenSettings],
  );

  const normalizedQuery = query.trim().toLowerCase();
  const filteredActions = useMemo(() => {
    if (!normalizedQuery) return actions;
    return actions.filter(
      (action) =>
        action.label.toLowerCase().includes(normalizedQuery) ||
        action.keywords.includes(normalizedQuery),
    );
  }, [actions, normalizedQuery]);

  const workspaceActions = useMemo(
    () => filteredActions.filter((action) => action.group === "workspace"),
    [filteredActions],
  );
  const sessionActions = useMemo(
    () => filteredActions.filter((action) => action.group === "session"),
    [filteredActions],
  );

  const renderAction = (action: SidePaneAction) => {
    const Icon = action.icon;
    return (
      <button
        key={action.id}
        type="button"
        role="listitem"
        className="workspace-side-pane-action"
        onClick={action.onSelect}
      >
        <Icon size={18} aria-hidden="true" />
        <span>{action.label}</span>
      </button>
    );
  };

  return (
    <dialog
      ref={dialog}
      id="workspace-side-pane"
      className={`workspace-files workspace-side-pane${expanded ? " workspace-files-expanded" : ""}`}
      aria-label="Workspace actions"
      onCancel={(event) => {
        event.preventDefault();
        if (expanded) setExpanded(false);
        else onClose();
      }}
      onKeyDown={(event) => {
        if (expanded) event.stopPropagation();
        if (event.key === "Escape") {
          event.preventDefault();
          if (expanded) setExpanded(false);
          else {
            dialog.current?.close();
            onClose();
          }
        }
      }}
    >
      <div className="workspace-side-pane-header">
        <button
          type="button"
          className="icon-button"
          onClick={() => setExpanded((value) => !value)}
          aria-label={expanded ? "Restore side panel" : "Expand side panel"}
          title={expanded ? "Restore side panel (Esc)" : "Expand side panel"}
        >
          {expanded ? <Minimize2 size={16} /> : <Maximize2 size={16} />}
        </button>
        <button
          type="button"
          className="icon-button"
          onClick={() => {
            dialog.current?.close();
            onClose();
          }}
          aria-label="Close side pane"
          title="Close side pane"
        >
          <X size={16} />
        </button>
      </div>
      <div className="workspace-side-pane-body">
        <div className="workspace-side-pane-search">
          <Search size={15} aria-hidden="true" />
          <input
            ref={searchInput}
            type="text"
            value={query}
            onChange={(event) => setQuery(event.target.value)}
            placeholder="Search actions…"
            aria-label="Search actions"
          />
        </div>
        {filteredActions.length > 0 ? (
          normalizedQuery ? (
            <div className="workspace-side-pane-list" role="list">
              {filteredActions.map(renderAction)}
            </div>
          ) : (
            <div className="workspace-side-pane-groups">
              <div className="workspace-side-pane-group">
                <div className="workspace-side-pane-group-label">Workspace</div>
                <div className="workspace-side-pane-list" role="list">
                  {workspaceActions.map(renderAction)}
                </div>
              </div>
              <div className="workspace-side-pane-divider" role="separator" />
              <div className="workspace-side-pane-group">
                <div className="workspace-side-pane-group-label">Session</div>
                <div className="workspace-side-pane-list" role="list">
                  {sessionActions.map(renderAction)}
                </div>
              </div>
            </div>
          )
        ) : (
          <p className="workspace-side-pane-empty" role="status">
            No actions match “{query.trim()}”.
          </p>
        )}
      </div>
    </dialog>
  );
}
