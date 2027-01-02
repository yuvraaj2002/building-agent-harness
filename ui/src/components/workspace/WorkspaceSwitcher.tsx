import { useEffect, useMemo, useRef, useState } from "react";
import { Check, ChevronsUpDown, Folder, Layers, Plus } from "lucide-react";
import { repoName } from "../../config";
import type { RunState, Session } from "../../types";
import "./WorkspaceSwitcher.css";

export interface WorkspaceSwitcherOption {
  path: string;
  name: string;
  shortPath: string;
  sessionCount: number;
  running: boolean;
  latest: number;
}

export interface WorkspaceSwitcherProps {
  workspacePaths: string[];
  sessions: Session[];
  runs: Record<string, RunState | undefined>;
  selectedWorkspace: string | null; // null = "All workspaces"
  onSelectWorkspace: (workspace: string | null) => void;
  onAddWorkspace: () => void;
  disabled?: boolean;
}

function formatShortPath(rawPath: string): string {
  const normalized = rawPath.replace(/[\\/]+$/, "");
  if (!normalized) return rawPath;
  const withTilde = normalized.replace(/^\/(?:Users|home)\/[^/]+/, "~");
  return withTilde;
}

export function WorkspaceSwitcher({
  workspacePaths,
  sessions,
  runs,
  selectedWorkspace,
  onSelectWorkspace,
  onAddWorkspace,
  disabled = false,
}: WorkspaceSwitcherProps) {
  const [open, setOpen] = useState(false);
  const [filter, setFilter] = useState("");
  const rootRef = useRef<HTMLDivElement>(null);
  const filterInputRef = useRef<HTMLInputElement>(null);

  const workspaces = useMemo<WorkspaceSwitcherOption[]>(() => {
    const byPath = new Map<string, WorkspaceSwitcherOption>();

    for (const path of workspacePaths) {
      if (!path) continue;
      byPath.set(path, {
        path,
        name: repoName(path),
        shortPath: formatShortPath(path),
        sessionCount: 0,
        running: false,
        latest: 0,
      });
    }

    for (const session of sessions) {
      const path = session.workspace;
      if (!path) continue;
      let entry = byPath.get(path);
      if (!entry) {
        entry = {
          path,
          name: repoName(path),
          shortPath: formatShortPath(path),
          sessionCount: 0,
          running: false,
          latest: 0,
        };
        byPath.set(path, entry);
      }
      entry.sessionCount += 1;
      entry.latest = Math.max(entry.latest, session.updated_at);
      if (runs[session.id]) {
        entry.running = true;
      }
    }

    // Disambiguate workspaces that share the same folder basename.
    const nameCounts = new Map<string, number>();
    for (const entry of byPath.values()) {
      nameCounts.set(entry.name, (nameCounts.get(entry.name) ?? 0) + 1);
    }
    for (const entry of byPath.values()) {
      if ((nameCounts.get(entry.name) ?? 0) > 1) {
        const parts = entry.path.replace(/[\\/]+$/, "").split(/[\\/]/).filter(Boolean);
        if (parts.length >= 2) {
          entry.name = `${parts[parts.length - 2]}/${parts[parts.length - 1]}`;
        }
      }
    }

    return [...byPath.values()].sort((a, b) => {
      if (b.latest !== a.latest) return b.latest - a.latest;
      return a.name.localeCompare(b.name);
    });
  }, [workspacePaths, sessions, runs]);

  const showFilter = workspaces.length > 4;
  const needle = filter.trim().toLowerCase();
  const filteredWorkspaces = useMemo(() => {
    if (!needle) return workspaces;
    return workspaces.filter(
      (ws) =>
        ws.name.toLowerCase().includes(needle) ||
        ws.path.toLowerCase().includes(needle),
    );
  }, [workspaces, needle]);

  const activeOption = selectedWorkspace
    ? workspaces.find((ws) => ws.path === selectedWorkspace) ?? null
    : null;

  const triggerTitle =
    selectedWorkspace === null
      ? "All workspaces"
      : activeOption?.name ?? repoName(selectedWorkspace);

  const triggerSubtitle =
    selectedWorkspace === null
      ? `${workspaces.length} ${workspaces.length === 1 ? "workspace" : "workspaces"}`
      : activeOption?.shortPath ?? formatShortPath(selectedWorkspace);

  const otherWorkspaceRunning = workspaces.some(
    (ws) => ws.running && ws.path !== selectedWorkspace,
  );

  useEffect(() => {
    if (!open) {
      setFilter("");
      return;
    }

    const handleMouseDown = (event: MouseEvent) => {
      if (!rootRef.current?.contains(event.target as Node)) {
        setOpen(false);
      }
    };
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        setOpen(false);
      }
    };

    document.addEventListener("mousedown", handleMouseDown);
    window.addEventListener("keydown", handleKeyDown);
    return () => {
      document.removeEventListener("mousedown", handleMouseDown);
      window.removeEventListener("keydown", handleKeyDown);
    };
  }, [open]);

  useEffect(() => {
    if (open && showFilter) {
      filterInputRef.current?.focus();
    }
  }, [open, showFilter]);

  function handleSelect(path: string | null) {
    setOpen(false);
    onSelectWorkspace(path);
  }

  function handleAdd() {
    setOpen(false);
    onAddWorkspace();
  }

  return (
    <div className="workspace-switcher" ref={rootRef}>
      <button
        type="button"
        className="workspace-switcher-trigger"
        disabled={disabled}
        aria-expanded={open}
        aria-haspopup="listbox"
        title={selectedWorkspace ?? "All workspaces"}
        onClick={() => setOpen((prev) => !prev)}
      >
        <span className="workspace-switcher-trigger-icon" aria-hidden="true">
          {selectedWorkspace === null ? <Layers size={15} /> : <Folder size={15} />}
        </span>
        <span className="workspace-switcher-trigger-text">
          <span className="workspace-switcher-trigger-title">{triggerTitle}</span>
          <span className="workspace-switcher-trigger-subtitle">{triggerSubtitle}</span>
        </span>
        <span className="workspace-switcher-trigger-right">
          {otherWorkspaceRunning && (
            <span
              className="workspace-switcher-live-dot"
              title="Active run in another workspace"
              aria-label="Active run in another workspace"
            />
          )}
          <ChevronsUpDown size={14} className="workspace-switcher-chevron" aria-hidden="true" />
        </span>
      </button>

      {open && (
        <div className="workspace-switcher-menu" role="listbox" aria-label="Workspaces">
          {showFilter && (
            <div className="workspace-switcher-filter-wrap">
              <input
                ref={filterInputRef}
                type="text"
                className="workspace-switcher-filter"
                placeholder="Filter workspaces…"
                aria-label="Filter workspaces"
                value={filter}
                onChange={(event) => setFilter(event.target.value)}
              />
            </div>
          )}

          <button
            type="button"
            role="option"
            aria-selected={selectedWorkspace === null}
            className={`workspace-switcher-option ${selectedWorkspace === null ? "selected" : ""}`}
            onClick={() => handleSelect(null)}
          >
            <Layers size={14} className="workspace-switcher-option-icon" aria-hidden="true" />
            <span className="workspace-switcher-option-body">
              <span className="workspace-switcher-option-name">All workspaces</span>
            </span>
            <span className="workspace-switcher-option-meta">
              <span className="workspace-switcher-count">{sessions.length}</span>
              <span className="workspace-switcher-check" aria-hidden="true">
                {selectedWorkspace === null && <Check size={14} />}
              </span>
            </span>
          </button>

          <div className="workspace-switcher-divider" role="separator" />

          <div className="workspace-switcher-list">
            {filteredWorkspaces.map((ws) => {
              const isSelected = selectedWorkspace === ws.path;
              return (
                <button
                  key={ws.path}
                  type="button"
                  role="option"
                  aria-selected={isSelected}
                  className={`workspace-switcher-option ${isSelected ? "selected" : ""}`}
                  title={ws.path}
                  onClick={() => handleSelect(ws.path)}
                >
                  <Folder size={14} className="workspace-switcher-option-icon" aria-hidden="true" />
                  <span className="workspace-switcher-option-body">
                    <span className="workspace-switcher-option-name">{ws.name}</span>
                    <span className="workspace-switcher-option-path">{ws.shortPath}</span>
                  </span>
                  <span className="workspace-switcher-option-meta">
                    {ws.running && (
                      <span
                        className="workspace-switcher-live-dot"
                        title="Running"
                        aria-label="Running"
                      />
                    )}
                    <span className="workspace-switcher-count">{ws.sessionCount}</span>
                    <span className="workspace-switcher-check" aria-hidden="true">
                      {isSelected && <Check size={14} />}
                    </span>
                  </span>
                </button>
              );
            })}
            {filteredWorkspaces.length === 0 && (
              <div className="workspace-switcher-empty">
                {needle ? "No matching workspaces" : "No workspaces yet"}
              </div>
            )}
          </div>

          <div className="workspace-switcher-divider" role="separator" />

          <button
            type="button"
            className="workspace-switcher-add"
            onClick={handleAdd}
          >
            <Plus size={14} aria-hidden="true" />
            <span>Add workspace…</span>
          </button>
        </div>
      )}
    </div>
  );
}
