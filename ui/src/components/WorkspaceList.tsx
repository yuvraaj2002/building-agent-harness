import { useEffect, useMemo, useRef, useState, type MouseEvent as ReactMouseEvent } from "react";
import {
  ChevronDown, ChevronRight, CirclePlus, Copy, Ellipsis, Folder, Plus, Trash2,
} from "lucide-react";
import { repoName } from "../config";
import type { RunState, Session } from "../types";

const UNGROUPED = "__ungrouped__";

interface Props {
  sessions: Session[];
  activeSessionId?: string;
  runs: Record<string, RunState | undefined>;
  search: string;
  collapsed: Set<string>;
  deleteDisabled?: boolean;
  onSelect: (id: string) => void;
  onDelete: (session: Session) => void;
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
  sessions, activeSessionId, runs, search, collapsed, deleteDisabled,
  onSelect, onDelete, onNewChat, onToggle,
}: Props) {
  const [menu, setMenu] = useState<{ key: string; name: string; x: number; y: number }>();
  const [now, setNow] = useState(() => Date.now());
  const menuRef = useRef<HTMLDivElement>(null);
  const needle = search.trim().toLowerCase();
  const searching = Boolean(needle);

  const { workspaces, ungrouped } = useMemo(() => {
    const byKey = new Map<string, WorkspaceGroup>();
    const loose: Session[] = [];
    for (const session of sessions) {
      if (needle && !session.title.toLowerCase().includes(needle)) continue;
      const key = session.source_repo || session.workspace;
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
    for (const group of byKey.values()) {
      group.sessions.sort((a, b) => b.updated_at - a.updated_at);
    }
    loose.sort((a, b) => b.updated_at - a.updated_at);
    return {
      workspaces: [...byKey.values()].sort((a, b) => b.latest - a.latest),
      ungrouped: loose,
    };
  }, [needle, sessions]);

  const activeSession = sessions.find((item) => item.id === activeSessionId);
  const activeGroup = activeSession ? activeSession.source_repo || activeSession.workspace : undefined;

  useEffect(() => {
    const timer = window.setInterval(() => setNow(Date.now()), 60_000);
    return () => window.clearInterval(timer);
  }, []);

  useEffect(() => {
    if (!menu) return;
    const close = () => setMenu(undefined);
    const onPointerDown = (event: PointerEvent) => {
      if (!menuRef.current?.contains(event.target as Node)) close();
    };
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key !== "Escape") return;
      event.preventDefault();
      event.stopPropagation();
      close();
    };
    window.addEventListener("pointerdown", onPointerDown);
    window.addEventListener("keydown", onKeyDown, true);
    window.addEventListener("resize", close);
    return () => {
      window.removeEventListener("pointerdown", onPointerDown);
      window.removeEventListener("keydown", onKeyDown, true);
      window.removeEventListener("resize", close);
    };
  }, [menu]);

  function toggleGroup(key: string) {
    if (searching) return;
    onToggle(key);
  }

  function openMenu(key: string, name: string, event: ReactMouseEvent) {
    event.preventDefault();
    event.stopPropagation();
    const bounds = event.currentTarget.getBoundingClientRect();
    setMenu({
      key,
      name,
      x: Math.max(8, Math.min(bounds.right - 180, window.innerWidth - 200)),
      y: Math.max(8, Math.min(bounds.bottom + 4, window.innerHeight - 120)),
    });
  }

  function copyPath(key: string) {
    setMenu(undefined);
    void navigator.clipboard?.writeText(key).catch(() => {
      /* Clipboard may be unavailable; nothing to recover. */
    });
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
        <button
          type="button"
          className="icon-button workspace-session-delete"
          aria-label={`Delete chat: ${title}`}
          title={running ? "Wait for the run to finish" : "Delete chat"}
          disabled={running || Boolean(deleteDisabled)}
          onClick={() => onDelete(chat)}
        >
          <Trash2 size={13} />
        </button>
      </div>
    );
  }

  if (!sessions.length) return <p className="sidebar-empty">No chats yet</p>;
  if (!workspaces.length && !ungrouped.length) {
    return <p className="sidebar-empty">No matching chats.</p>;
  }

  return (
    <div className="workspace-groups">
      {workspaces.map((group) => {
        const open = searching || !collapsed.has(group.key);
        return (
          <section className="workspace-group" key={group.key}>
            <div className="workspace-group-header" data-active={activeGroup === group.key}>
              <button
                type="button"
                className="workspace-group-toggle"
                aria-expanded={open}
                title={searching ? group.name : `${open ? "Collapse" : "Expand"} ${group.name}`}
                onClick={() => toggleGroup(group.key)}
              >
                {open ? <ChevronDown size={14} /> : <ChevronRight size={14} />}
                <span className="workspace-group-name">{group.name}</span>
              </button>
              <button
                type="button"
                className="icon-button workspace-group-action"
                aria-label={`Actions for ${group.name}`}
                title="Workspace actions"
                onClick={(event) => openMenu(group.key, group.name, event)}
              >
                <Ellipsis size={15} />
              </button>
              <button
                type="button"
                className="icon-button workspace-group-action"
                aria-label={`New chat in ${group.name}`}
                title={`New chat in ${group.name}`}
                onClick={() => onNewChat(group.key)}
              >
                <CirclePlus size={16} />
              </button>
            </div>
            {open && (
              <div className="workspace-session-list">
                {group.sessions.map(renderSession)}
              </div>
            )}
          </section>
        );
      })}
      {ungrouped.length > 0 && (
        <section className="workspace-group" key={UNGROUPED}>
          <div className="workspace-ungrouped-heading">
            <Folder size={15} />
            <span>Ungrouped</span>
          </div>
          <div className="workspace-session-list">
            {ungrouped.map(renderSession)}
          </div>
        </section>
      )}
      {menu && (
        <div
          ref={menuRef}
          className="workspace-menu"
          role="menu"
          aria-label={`Actions for ${menu.name}`}
          style={{ left: menu.x, top: menu.y }}
        >
          <button
            type="button"
            role="menuitem"
            onClick={() => {
              setMenu(undefined);
              onNewChat(menu.key);
            }}
          >
            <Plus size={14} /> New chat
          </button>
          <button type="button" role="menuitem" onClick={() => copyPath(menu.key)}>
            <Copy size={14} /> Copy path
          </button>
        </div>
      )}
    </div>
  );
}
