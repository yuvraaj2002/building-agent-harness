import { useLayoutEffect, useMemo, useRef, useState } from "react";
import { Bot, FileText, Maximize2, Minimize2, Search, SquareTerminal, X } from "lucide-react";

interface Props {
  onOpenFiles: () => void;
  onOpenTerminal: () => void;
  onOpenAgents: () => void;
  onClose: () => void;
}

interface SidePaneAction {
  id: string;
  label: string;
  keywords: string;
  icon: typeof FileText;
  onSelect: () => void;
}

export function WorkspaceSidePane({
  onOpenFiles,
  onOpenTerminal,
  onOpenAgents,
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
        label: "Agents",
        keywords: "agents subagents workspace bots",
        icon: Bot,
        onSelect: onOpenAgents,
      },
    ],
    [onOpenFiles, onOpenTerminal, onOpenAgents],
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
          <div className="workspace-side-pane-list" role="list">
            {filteredActions.map((action) => {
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
            })}
          </div>
        ) : (
          <p className="workspace-side-pane-empty" role="status">
            No actions match “{query.trim()}”.
          </p>
        )}
      </div>
    </dialog>
  );
}
