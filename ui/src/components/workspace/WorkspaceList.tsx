import { useEffect, useId, useMemo, useRef, useState } from "react";
import {
  ChevronDown, ChevronRight, CirclePlus, Folder, MoreHorizontal, Plus, Settings2, Trash2,
} from "lucide-react";
import { repoName } from "../../config";
import type { RunState, Session } from "../../types";

function RowActions({ label, actions }: {
  label: string;
  actions: { label: string; icon: typeof Trash2; onClick: () => void; disabled?: boolean; danger?: boolean }[];
}) {
  const id = useId();
  const menu = useRef<HTMLDivElement>(null);
  const [position, setPosition] = useState({ top: 0, left: 0 });
  return <>
    <button type="button" className="icon-button row-actions-trigger" aria-label={label}
      title={label} popoverTarget={id} onClick={event => {
        const rect = event.currentTarget.getBoundingClientRect();
        setPosition({ top: Math.min(rect.bottom + 4, window.innerHeight - 160), left: Math.min(rect.left, window.innerWidth - 230) });
      }}><MoreHorizontal size={17} /></button>
    <div id={id} ref={menu} popover="auto" className="row-actions-menu" style={position} aria-label={label}>
      {actions.map(({ label: text, icon: Icon, onClick, disabled, danger }) =>
        <button key={text} type="button" disabled={disabled} data-danger={danger}
          onClick={() => { menu.current?.hidePopover(); onClick(); }}><Icon size={15} />{text}</button>)}
    </div>
  </>;
}

const UNGROUPED = "__ungrouped__";

interface Props {
  sessions: Session[];
  workspacePaths?: string[];
  cursors?: Record<string, string | null>;
  paging?: Record<string, boolean>;
  onLoadMore?: (path: string) => void;
  activeSessionId?: string;
  runs: Record<string, RunState | undefined>;
  search: string;
  collapsed: Set<string>;
  selectedWorkspace?: string | null;
  deleteDisabled?: boolean;
  onSelect: (id: string) => void;
  onDelete: (session: Session) => void;
  onDeleteWorkspace: (path: string) => void;
  onWorkspaceSettings: (path: string) => void;
  onNewChat: (workspace: string) => void;
  onToggle: (workspace: string) => void;
}

interface WorkspaceGroup {
  key: string;
  name: string;
  sessions: Session[];
  latest: number;
}

function sessionTitle(session: Session) {
  return session.title === "New session" ? "New chat" : session.title;
}

function relativeTime(updatedAt: number, now: number) {
  const seconds = Math.max(0, Math.floor((now - updatedAt) / 1000));
  if (seconds < 60) return "now";
  const minutes = Math.floor(seconds / 60);
  if (minutes < 60) return `${minutes}min`;
  const hours = Math.floor(minutes / 60);
  if (hours < 24) return `${hours}h`;
  const days = Math.floor(hours / 24);
  if (days < 30) return `${days}d`;
  const months = Math.floor(days / 30);
  if (months < 12) return `${months}mo`;
  return `${Math.floor(months / 12)}y`;
}

export function WorkspaceList({
  sessions, activeSessionId, runs, search, collapsed, selectedWorkspace = null, deleteDisabled, workspacePaths = [], cursors = {}, paging = {}, onLoadMore,
  onSelect, onDelete, onDeleteWorkspace, onWorkspaceSettings, onNewChat, onToggle,
}: Props) {
  const [now, setNow] = useState(() => Date.now());
  const needle = search.trim().toLowerCase();
  const searching = Boolean(needle);

  const { workspaces, ungrouped } = useMemo(() => {
    const byKey = new Map<string, WorkspaceGroup>();
    const loose: Session[] = [];
    for (const key of workspacePaths) byKey.set(key, {key, name: repoName(key), sessions: [], latest: 0});
    for (const session of sessions) {
      if (needle && !session.title.toLowerCase().includes(needle)) continue;
      const key = session.workspace;
      if (!key) {
        loose.push(session);
        continue;
      }
      let group = byKey.get(key);
      if (!group) {
        group = { key, name: repoName(key), sessions: [], latest: 0 };
        byKey.set(key, group);
      }
      group.sessions.push(session);
      group.latest = Math.max(group.latest, session.updated_at);
    }
    // Disambiguate workspaces that share the same folder basename.
    const counts = new Map<string, number>();
    for (const group of byKey.values()) {
      counts.set(group.name, (counts.get(group.name) ?? 0) + 1);
    }
    for (const group of byKey.values()) {
      if ((counts.get(group.name) ?? 0) > 1) {
        const parts = group.key.replace(/[\\/]+$/, "").split(/[\\/]/).filter(Boolean);
        if (parts.length >= 2) {
          group.name = `${parts[parts.length - 2]}/${parts[parts.length - 1]}`;
        }
      }
    }
    // Keep the server’s stable creation-time pagination order.
    loose.sort((a, b) => b.updated_at - a.updated_at);
    return {
      workspaces: [...byKey.values()].sort((a, b) => b.latest - a.latest),
      ungrouped: loose,
    };
  }, [needle, sessions, workspacePaths]);

  const activeSession = sessions.find((item) => item.id === activeSessionId);
  const activeGroup = activeSession?.workspace;
  const scopedWorkspace = !searching && selectedWorkspace ? selectedWorkspace : null;
  const visibleWorkspaces = scopedWorkspace
    ? workspaces.filter((group) => group.key === scopedWorkspace)
    : workspaces;
  const visibleUngrouped = scopedWorkspace ? [] : ungrouped;

  useEffect(() => {
    const timer = window.setInterval(() => setNow(Date.now()), 60_000);
    return () => window.clearInterval(timer);
  }, []);

  function toggleGroup(key: string) {
    if (searching || scopedWorkspace) return;
    onToggle(key);
  }

  function renderSession(chat: Session) {
    const title = sessionTitle(chat);
    const running = Boolean(runs[chat.id]);
    return (
      <div className="workspace-session-row" key={chat.id}>
        <button
          type="button"
          className={`workspace-session-item ${chat.id === activeSessionId ? "selected" : ""}`}
          onClick={() => onSelect(chat.id)}
          aria-current={chat.id === activeSessionId ? "page" : undefined}
        >
          {running && <span className="chat-live-dot" />}
          <span className="workspace-session-title" title={title}>{title}</span>
          <span className="workspace-session-time" title={new Date(chat.updated_at).toLocaleString()}>
            {relativeTime(chat.updated_at, now)}
          </span>
        </button>
        <div className="workspace-session-actions" role="group" aria-label={`Session actions: ${title}`}>
          <button type="button" className="icon-button" title="Delete session" data-danger="true"
            aria-label={`Delete session: ${title}`} disabled={running || Boolean(deleteDisabled)}
            onClick={() => onDelete(chat)}><Trash2 size={15} /></button>
        </div>
      </div>
    );
  }

  if (!sessions.length && !workspacePaths.length) return <p className="sidebar-empty">No chats yet</p>;
  if (!visibleWorkspaces.length && !visibleUngrouped.length) {
    return <p className="sidebar-empty">No matching chats.</p>;
  }

  return (
    <div className="workspace-groups">
      {visibleWorkspaces.map((group) => {
        const open = searching || Boolean(scopedWorkspace) || !collapsed.has(group.key);
        return (
          <section className="workspace-group" key={group.key}>
            <div className="workspace-group-header" data-active={activeGroup === group.key}>
              <button
                type="button"
                className="workspace-group-toggle"
                aria-expanded={open}
                title={searching ? `${group.name} (${group.key})` : `${open ? "Collapse" : "Expand"} ${group.name} (${group.key})`}
                onClick={() => toggleGroup(group.key)}
              >
                {open ? <ChevronDown size={14} /> : <ChevronRight size={14} />}
                <span className="workspace-group-name">{group.name}</span>
              </button>
              <button
                type="button"
                className="icon-button workspace-group-action"
                aria-label={`New chat in ${group.name}`}
                title={`New chat in ${group.name}`}
                onClick={() => onNewChat(group.key)}
              >
                <Plus size={14} />
              </button>
              <RowActions label={`Workspace actions: ${group.name}`} actions={[
                { label: "New session", icon: CirclePlus, onClick: () => onNewChat(group.key) },
                { label: "Workspace settings", icon: Settings2, onClick: () => onWorkspaceSettings(group.key) },
                { label: "Delete workspace", icon: Trash2, onClick: () => onDeleteWorkspace(group.key),
                  disabled: Boolean(deleteDisabled) || group.sessions.some(chat => Boolean(runs[chat.id])), danger: true },
              ]} />
            </div>
            {open && (
              <div className="workspace-session-list workspace-session-thread">
                {group.sessions.map(renderSession)}
                {!group.sessions.length && <p className="sidebar-empty">No conversations yet</p>}
                {cursors[group.key] && <button className="secondary-button" disabled={paging[group.key]} onClick={() => onLoadMore?.(group.key)}>
                  {paging[group.key] ? "Loading…" : "Load more"}
                </button>}
              </div>
            )}
          </section>
        );
      })}
      {visibleUngrouped.length > 0 && (
        <section className="workspace-group" key={UNGROUPED}>
          <div className="workspace-ungrouped-heading">
            <Folder size={15} />
            <span>Ungrouped</span>
          </div>
          <div className="workspace-session-list">
            {visibleUngrouped.map(renderSession)}
          </div>
        </section>
      )}
    </div>
  );
}
