import { useEffect, useRef, useState } from "react";
import {
  GitCommitHorizontal,
  ArrowRight,
  ChevronRight,
  CircleAlert,
  CircleCheck,
  Gauge,
  FileSearch,
  Folder,
  FolderOpen,
  GitBranch,
  MessageSquare,
  Moon,
  PanelLeft,
  PanelRight,
  Plus,
  Search,
  Settings2,
  Sun,
  Trash2,
  X,
} from "lucide-react";
import { WelcomeScreen } from "./components/WelcomeScreen";
import { Landscape } from "./components/Landscape";
import { DeleteChatDialog } from "./components/DeleteChatDialog";
import type { Session } from "./types";
import { SLASH_COMMANDS, type SlashCommandName } from "./lib/commands";
import { ContextDialog } from "./components/ContextDialog";
import { ModelDialog } from "./components/ModelDialog";
import { SettingsScreen } from "./components/SettingsScreen";
import { WorkspaceFiles } from "./components/WorkspaceFiles";
import { Composer } from "./components/Composer";
import { Conversation, Mark } from "./components/Conversation";
import { useHarness } from "./hooks/useHarness";
import { readPreferences, repoName, type Preferences } from "./config";
import { isTauri, pickWorkspaceDirectory } from "./desktop";

import { inspectWorkspace, type WorkspaceInspection } from "./api/client";

const suggestions = [
  {
    icon: Folder,
    label: "Explore codebase",
    prompt:
      "Explore this repository. Explain its structure, main components, and how they fit together.",
  },
  {
    icon: FileSearch,
    label: "Find bugs",
    prompt:
      "Read the code and identify a concrete bug or edge case. Explain the issue with file evidence; do not change files.",
  },
  {
    icon: GitBranch,
    label: "Explain latest commit",
    prompt:
      "Explore the code relevant to the latest commit and explain its behavior with file evidence.",
  },
];

function WorkspaceDialog({
  newChat,
  preferences,
  onSave,
  onClose,
}: {
  newChat: boolean;
  preferences: Preferences;
  onSave: (prefs: Preferences, baseline: string, excludeChanges: boolean) => Promise<void>;
  onClose: () => void;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [values, setValues] = useState(preferences);

  const [saving, setSaving] = useState(false);
  const [picking, setPicking] = useState(false);
  const [error, setError] = useState("");
  const desktop = isTauri();
  const [inspection, setInspection] = useState<WorkspaceInspection | null>(null);
  const [inspectionError, setInspectionError] = useState("");
  const [inspecting, setInspecting] = useState(false);
  const [inspectionPath, setInspectionPath] = useState("");
  const [recheck, setRecheck] = useState(0);
  const [excludeChanges, setExcludeChanges] = useState(false);
  const currentInspection = inspectionPath === values.repo.trim() ? inspection : null;
  useEffect(() => {
    let active = true;
    const timer = window.setTimeout(() => {
      setInspection(null);
      setExcludeChanges(false);
      setInspectionError("");
      if (!values.repo.trim()) {
        setInspecting(false);
        return;
      }
      setInspecting(true);
      void inspectWorkspace(values.repo.trim()).then((result) => {
        if (active) {
          setInspection(result);
          setInspectionPath(values.repo.trim());
        }
      }).catch((err: unknown) => {
        if (active) setInspectionError(err instanceof Error ? err.message : String(err));
      }).finally(() => { if (active) setInspecting(false); });
    }, 300);
    return () => { active = false; window.clearTimeout(timer); };
  }, [values.repo, recheck]);
  useEffect(() => {
    const el = dialog.current;
    el?.showModal();
    return () => el?.close();
  }, []);
  return (
    <dialog
      className="settings-dialog"
      aria-label={newChat ? "New chat" : "Set up a workspace"}
      ref={dialog}
      onCancel={(event) => { event.preventDefault(); if (!saving) onClose(); }}
      onClick={(e) => {
        if (e.target === dialog.current && !saving) onClose();
      }}
    >
      <div className="dialog-heading">
        <div>
          <h2>{newChat ? "New chat" : "Set up a workspace"}</h2>
        </div>
        <button
          className="icon-button"
          onClick={onClose}
          disabled={saving}
          aria-label="Close workspace setup"
        >
          <X size={18} />
        </button>
      </div>
      <form
        onSubmit={(e) => {
          e.preventDefault();
          if (saving || !values.model.trim() || !currentInspection?.head || inspecting || (currentInspection.dirty && !excludeChanges)) return;
          setSaving(true);
          setError("");
          void onSave({ ...values, repo: currentInspection.repository_root }, currentInspection.head, excludeChanges)
            .catch((err: unknown) =>
              setError(err instanceof Error ? err.message : String(err)),
            )
            .finally(() => setSaving(false));
        }}
      >
        {!newChat && <><div className="settings-field">
          <label htmlFor="workspace-path">Workspace path</label>
          <div className="workspace-path-row">
            <input
              id="workspace-path"
              aria-label="Workspace path"
              autoFocus
              required
              disabled={saving}
              value={values.repo}
              onChange={(e) => setValues({ ...values, repo: e.target.value })}
              placeholder="/path/to/your/project"
            />
            {desktop && (
              <button
                type="button"
                className="secondary-button"
                disabled={picking || saving}
                onClick={() => {
                  setPicking(true);
                  setError("");
                  void pickWorkspaceDirectory()
                    .then((folder) => {
                      if (folder) setValues((current) => ({ ...current, repo: folder }));
                    })
                    .catch((err: unknown) =>
                      setError(err instanceof Error ? err.message : String(err)),
                    )
                    .finally(() => setPicking(false));
                }}
              >
                <FolderOpen size={14} />
                {picking ? "Choosing…" : "Choose"}
              </button>
            )}
          </div>
          <small>
            {desktop
              ? "Choose a folder on this Mac, or paste a path. The harness server must be running locally."
              : "A local directory accessible to the harness server."}
          </small>
        </div>
        <div className="settings-field">
          <label htmlFor="setup-model">Ollama model</label>
          <input id="setup-model" required disabled={saving} value={values.model} readOnly />
          <small>Harness currently uses LiquidAI LFM 2.5 through your local Ollama.</small>
        </div></>}
        <div className="inspection" aria-live="polite">
          {inspecting && <p>Inspecting repository…</p>}
          {inspectionError && <p className="field-error" role="alert">{inspectionError}</p>}
          {currentInspection && <div className="settings-field">
            <strong>{currentInspection.repository_root}</strong>
            <p>{currentInspection.head ? `Latest commit: ${currentInspection.head.slice(0, 12)}` : "No commits yet. Create an initial commit, then recheck."}</p>
            <p>{currentInspection.dirty ? "Local changes detected" : "Working tree is clean"}: {currentInspection.staged.length} staged, {currentInspection.unstaged.length} unstaged, {currentInspection.untracked.length} untracked.</p>
            {currentInspection.dirty && <details><summary>Changed files</summary>
              {(["staged", "unstaged", "untracked"] as const).map((kind) => <div key={kind}><strong>{kind}</strong><ul>{currentInspection[kind].map((path) => <li key={path}>{path}</li>)}</ul></div>)}
            </details>}
            <p>Harness starts a separate working copy from this commit. It excludes ignored files and skips dependency installation.</p>
            {currentInspection.dirty && <label className="snapshot-confirmation">
              <input type="checkbox" checked={excludeChanges} disabled={saving} onChange={(event) => setExcludeChanges(event.target.checked)} />
              Start from commit {currentInspection.head?.slice(0, 12)} and exclude my staged, unstaged and untracked changes.
            </label>}
          </div>}
          <button type="button" className="secondary-button" disabled={saving || inspecting || !values.repo.trim()} onClick={() => { setInspection(null); setExcludeChanges(false); setRecheck((value) => value + 1); }}>Recheck repository</button>
        </div>
        {error && (
          <p className="field-error" role="alert">
            {error}
          </p>
        )}
        <div className="dialog-footer">
          <button type="button" className="secondary-button" disabled={saving} onClick={onClose}>
            Cancel
          </button>
          <button className="primary-button" disabled={saving || inspecting || !values.model.trim() || !currentInspection?.head || (currentInspection.dirty && !excludeChanges)}>
            {saving ? "Creating workspace…" : "Start from this commit"}
            <ArrowRight size={14} />
          </button>
        </div>
      </form>
    </dialog>
  );
}

export default function App() {
  const [preferences, setPreferences] = useState(readPreferences);
  const [draft, setDraft] = useState("");
  const [contextSessionId, setContextSessionId] = useState<string | null>(null);
  const [modelDialogOpen, setModelDialogOpen] = useState(false);
  const [navOpen, setNavOpen] = useState(false);
  const [sidebarHidden, setSidebarHidden] = useState(false);
  const [filesOpen, setFilesOpen] = useState(false);
  const filesToggle = useRef<HTMLButtonElement>(null);
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [workspaceOpen, setWorkspaceOpen] = useState<"setup" | "chat" | null>(null);
  const [selectedWorkspace, setSelectedWorkspace] = useState<string | null>(null);
  const [deleteTarget, setDeleteTarget] = useState<Session | null>(null);
  const [pickingWorkspace, setPickingWorkspace] = useState(false);
  const [search, setSearch] = useState("");
  const [searchOpen, setSearchOpen] = useState(false);
  const [theme, setTheme] = useState(
    () => document.documentElement.dataset.theme || "light",
  );
  const input = useRef<HTMLTextAreaElement>(null);
  const searchInput = useRef<HTMLInputElement>(null);
  const harness = useHarness();
  const {
    sessions,
    activeSession: session,
    activeRun,
    runs,
    booting,
    error,
    newSession,
    changeSessionModel,
    send,
  } = harness;
  const { compactionResult, dismissCompaction } = harness;
  const busy = Boolean(activeRun);
  const texture = useRef<HTMLDivElement>(null);
  const empty = !session?.messages.length;
  const currentRepo = session?.source_repo || session?.workspace || preferences.repo;
  const currentModel = session?.model || preferences.model;
  const chatSessions = sessions.filter((item) => item.workspace || item.messages.length);
  const visibleSessions = chatSessions.filter((s) =>
    s.title.toLowerCase().includes(search.toLowerCase()),
  );

  useEffect(() => {
    document.documentElement.dataset.theme = theme;
    try {
      localStorage.setItem("harness.theme", theme);
    } catch {
      /* optional */
    }
    document
      .querySelector('meta[name="theme-color"]')
      ?.setAttribute("content", getComputedStyle(document.documentElement).getPropertyValue("--bg").trim());
  }, [theme]);
  useEffect(() => {
    if (searchOpen) searchInput.current?.focus();
  }, [searchOpen]);
  const startNew = () => {
    setSelectedWorkspace(currentRepo);
    setWorkspaceOpen(currentRepo ? "chat" : "setup");
    setNavOpen(false);
  };
  useEffect(() => {
    const handle = (e: KeyboardEvent) => {
      if (settingsOpen || workspaceOpen || deleteTarget || modelDialogOpen || contextSessionId) return;
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setSearchOpen(true);
        setSidebarHidden(false);
        setNavOpen(true);
      }
      if (
        (e.metaKey || e.ctrlKey) &&
        e.shiftKey &&
        e.key.toLowerCase() === "o"
      ) {
        e.preventDefault();
        setSelectedWorkspace(currentRepo);
        setWorkspaceOpen(currentRepo ? "chat" : "setup");
      }
      if (e.key === "Escape") {
        setNavOpen(false);
        if (!navOpen && !searchOpen) setFilesOpen(false);
        setSearchOpen(false);
      }
    };
    window.addEventListener("keydown", handle);
    return () => window.removeEventListener("keydown", handle);
  }, [currentRepo, settingsOpen, workspaceOpen, deleteTarget, modelDialogOpen, contextSessionId, navOpen, searchOpen]);
  const executeCommand = (name: SlashCommandName) => {
    if (!session || busy) return;
    const commands: Record<SlashCommandName, () => void | Promise<void>> = {
      "/context": () => setContextSessionId(session.id),
      "/compact": () => harness.compactHistory(session.id),
      "/clear": async () => {
        if (await harness.clearHistory(session.id)) {
          setDraft("");
          setContextSessionId(null);
        }
      },
      "/model": () => setModelDialogOpen(true),
    };
    void commands[name]();
    setDraft("");
  };
  const submit = (skillName?: string) => {
    const text = draft.trim();
    if (!text || busy || !session) return;
    const command = SLASH_COMMANDS.find((entry) => entry.name === text.toLowerCase());
    if (command) {
      executeCommand(command.name);
      return;
    }
    if (!session.workspace) return;
    void send(draft, skillName);
    setDraft("");
  };
  const chooseWorkspace = async () => {
    if (pickingWorkspace) return;
    if (!isTauri()) {
      setWorkspaceOpen("setup");
      return;
    }
    setPickingWorkspace(true);
    try {
      const folder = await pickWorkspaceDirectory();
      if (!folder) return;
      setSelectedWorkspace(folder);
      setWorkspaceOpen("setup");
    } finally {
      setPickingWorkspace(false);
    }
  };
  const createWorkspace = async (values: Preferences, baseline: string, excludeChanges: boolean) => {
    if (!(await newSession({
      repo: values.repo, model: values.model.trim(),
      baseline_sha: baseline, exclude_local_changes: excludeChanges,
    }))) throw new Error("Could not create the session. Check the connection and recheck the repository before retrying.");
    setDraft("");
    setPreferences(values);
    try {
      localStorage.setItem("harness.preferences", JSON.stringify(values));
    } catch {
      /* optional */
    }
    setSelectedWorkspace(null);
    setWorkspaceOpen(null);
  };

  return (
    <div
      className={`app-shell ${sidebarHidden ? "sidebar-hidden" : ""} ${navOpen ? "nav-open" : ""}`}
    >
      {navOpen && (
        <button
          className="sidebar-backdrop"
          onClick={() => setNavOpen(false)}
          aria-label="Close sidebar"
        />
      )}
      <aside className="sidebar" aria-label="Workspace navigation">
        <div className="sidebar-brand">
          <div className="brand">
            <Mark small />
            <span>
              Harness
            </span>
          </div>
          <button
            className="icon-button sidebar-collapse"
            aria-label="Hide sidebar"
            onClick={() => {
              setSidebarHidden(true);
              setNavOpen(false);
            }}
          >
            <PanelLeft size={17} />
          </button>
        </div>
        <nav className="primary-nav">
          <button
            className="nav-item new-chat"
            onClick={() => void startNew()}
            disabled={booting}
          >
            <Plus size={17} />
            <span>New chat</span>
            <kbd>⇧ ⌘ O</kbd>
          </button>
          <button
            className="nav-item"
            onClick={() => setSearchOpen(!searchOpen)}
          >
            <Search size={16} />
            <span>Search chats</span>
            <kbd>⌘ K</kbd>
          </button>
        </nav>
        {searchOpen && (
          <div className="sidebar-search">
            <Search size={14} />
            <input
              ref={searchInput}
              placeholder="Find a conversation…"
              aria-label="Search chats"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
            />
            <button
              className="icon-button"
              aria-label="Clear search"
              onClick={() => {
                setSearch("");
                setSearchOpen(false);
              }}
            >
              <X size={12} />
            </button>
          </div>
        )}
        <div className="sidebar-section-heading">
          <span>Workspace</span>
          <button
            className="icon-button"
            onClick={() => void chooseWorkspace()}
            disabled={pickingWorkspace}
            aria-label="Choose workspace folder"
          >
            <Plus size={13} />
          </button>
        </div>
        <div className="workspace-nav" title={currentRepo}>
          <Folder size={16} />
          <span>{session?.workspace ? repoName(currentRepo) : "No workspace"}</span>
        </div>
        {session?.baseline_sha && (
          <span className="working-copy">
            <GitCommitHorizontal size={13} /> Base commit
            <code>{session.baseline_sha.slice(0, 8)}</code>
          </span>
        )}
        <div className="chat-section">
          <div className="sidebar-section-heading">
            <span>Chats</span>
            <span className="chat-count">{chatSessions.length}</span>
          </div>
          <div className="chat-list">
            {visibleSessions.map((chat) => (
              <div className="chat-row" key={chat.id}>
                <button
                  className={`chat-item ${chat.id === session?.id ? "selected" : ""}`}
                  onClick={() => {
                    harness.selectSession(chat.id);
                    setDraft("");
                    setNavOpen(false);
                  }}
                  aria-current={chat.id === session?.id ? "page" : undefined}
                >
                  {runs[chat.id] ? (
                    <span className="chat-live-dot" />
                  ) : (
                    <MessageSquare size={14} />
                  )}
                  <span>
                    {chat.title === "New session" ? "New chat" : chat.title}
                  </span>
                </button>
                <button
                  className="icon-button chat-delete"
                  aria-label={`Delete chat: ${chat.title === "New session" ? "New chat" : chat.title}`}
                  title={
                    runs[chat.id] ? "Wait for the run to finish" : "Delete chat"
                  }
                  disabled={Boolean(runs[chat.id]) || pickingWorkspace}
                  onClick={() => setDeleteTarget(chat)}
                >
                  <Trash2 size={13} />
                </button>
              </div>
            ))}
            {!chatSessions.length && (
              <p className="sidebar-empty">
                No chats yet
              </p>
            )}
            {chatSessions.length > 0 && !visibleSessions.length && (
              <p className="sidebar-empty">No matching chats.</p>
            )}
          </div>
        </div>
        <div className="sidebar-bottom">
          <button
            className="nav-item settings-link"
            onClick={() => { setNavOpen(false); setSettingsOpen(true); }}
          >
            <Settings2 size={18} />
            <span>Settings</span>
            <ChevronRight size={14} />
          </button>
        </div>
      </aside>

      <main className="main-panel">
        <header className="topbar">
          <div className="topbar-left">
            <button
              className="icon-button show-sidebar"
              aria-label="Show sidebar"
              onClick={() => {
                setSidebarHidden(false);
                setNavOpen(true);
              }}
            >
              <PanelLeft size={18} />
            </button>
            {session?.workspace ? (
              <>
                <Folder size={15} className="muted" />
                <span className="breadcrumb-workspace" title={currentRepo}>{repoName(currentRepo)}</span>
                <ChevronRight size={13} className="muted" />
                <span className="breadcrumb-chat">{empty ? "New chat" : session.title}</span>
              </>
            ) : <span className="breadcrumb-workspace">Workspace setup</span>}
          </div>
          <div className="topbar-right">
            {session?.workspace && (
              <>
                <button className="context-button" title="Session context" aria-label="Session context"
                  onClick={() => setContextSessionId(session.id)}>
                  <Gauge size={16} />
                  <span>{session.context ? Math.round(session.context.occupancy_percent) + "%" : "Context"}</span>
                </button>
                <button
                  ref={filesToggle}
                  className="workspace-files-toggle"
                  aria-expanded={filesOpen}
                  aria-controls={filesOpen ? "workspace-files-panel" : undefined}
                  aria-label="Workspace files"
                  title="Workspace files"
                  onClick={() => setFilesOpen((open) => !open)}
                >
                  <PanelRight size={16} />
                  <span>Files</span>
                </button>
              </>
            )}
            <div className="theme-picker" role="group" aria-label="Appearance">
              {(["light", "dark"] as const).map((mode) => {
                const Icon = mode === "light" ? Sun : Moon;
                const name = mode === "light" ? "Day" : "Night";
                return <button key={mode} aria-label={name + " theme"} title={name + " theme"}
                  aria-pressed={theme === mode} onClick={() => setTheme(mode)}>
                  <Icon size={15} />
                </button>;
              })}
            </div>
          </div>
        </header>
        {error && (
          <div className="connection-banner" role="alert">
            <CircleAlert size={16} />
            <div>
              <strong>Couldn’t connect to your workspace</strong>
              <span>{error}</span>
            </div>
            <button
              className="secondary-button"
              onClick={() => setWorkspaceOpen("setup")}
            >
              Choose workspace
            </button>
            <button
              className="icon-button"
              onClick={harness.dismissError}
              aria-label="Dismiss error"
            >
              <X size={14} />
            </button>
          </div>
        )}
        {compactionResult && compactionResult.sessionId === session?.id && (
          <div
            key={compactionResult.id}
            className="compaction-toast"
            role={compactionResult.failed ? "alert" : "status"}
            onAnimationEnd={(event) => {
              if (event.animationName === "compaction-fade") dismissCompaction();
            }}
          >
            {compactionResult.failed ? (
              <>
                <CircleAlert size={22} />
                <strong>Couldn’t compact this session</strong>
                <span>{compactionResult.message}</span>
              </>
            ) : (
              <>
                <CircleCheck size={24} />
                <strong>Context compacted</strong>
                <div className="compaction-counts">
                  <div>Before<b>{compactionResult.before.toLocaleString()}</b></div>
                  <ArrowRight size={18} aria-hidden="true" />
                  <div>After<b>{compactionResult.after.toLocaleString()}</b></div>
                </div>
                <div className="compaction-track" aria-hidden="true">
                  <div style={{
                    width: `${100 * compactionResult.after / Math.max(compactionResult.before, compactionResult.after, 1)}%`,
                  }} />
                </div>
                <span>
                  {compactionResult.before > compactionResult.after
                    ? `${(compactionResult.before - compactionResult.after).toLocaleString()} input tokens freed`
                    : "Input tokens before and after summarization"}
                </span>
              </>
            )}
            <button
              className="icon-button"
              onClick={dismissCompaction}
              aria-label="Dismiss compaction result"
            >
              <X size={14} />
            </button>
          </div>
        )}
        <div className="session-content">
          <div
            className={`main-stage ${empty ? "is-empty" : ""}`}
            onPointerMove={(event) => {
              const grid = texture.current;
              if (!grid || event.pointerType !== "mouse" ||
                  window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;
              const bounds = grid.getBoundingClientRect();
              grid.style.setProperty("--spot", `${event.clientX - bounds.left}px ${event.clientY - bounds.top}px`);
            }}
            onPointerLeave={() => texture.current?.style.removeProperty("--spot")}
          >
            <div ref={texture} className="stage-grid" data-working={busy} aria-hidden="true" />
            {empty && !session?.workspace ? (
              <WelcomeScreen night={theme === "dark"} booting={booting} onStart={chooseWorkspace} />
            ) : empty ? (
              <div className="welcome">
                <Landscape night={theme === "dark"} />
                <h1>What are we building?</h1>
              </div>
            ) : (
              session && <Conversation key={session.id} session={session} run={activeRun} />
            )}
            {(!empty || session?.workspace) && <div className="bottom-zone">
              <Composer
                sessionId={session?.id}
                key={session?.id}
                draft={draft}
                setDraft={setDraft}
                onSend={submit}
                onCommand={executeCommand}
                onDisconnect={harness.canDisconnect ? harness.disconnect : undefined}
                busy={busy}
                disabled={booting || !session?.workspace || pickingWorkspace}
                model={currentModel}
                inputRef={input}
              />
              {empty && (
                <div className="suggestions">
                  {suggestions.map(({ icon: Icon, label, prompt }) => (
                    <button className="suggestion-card" key={label} onClick={() => {
                      setDraft(prompt);
                      input.current?.focus();
                    }}>
                      <Icon size={15} />{label}
                    </button>
                  ))}
                </div>
              )}
            </div>}
          </div>
          {filesOpen && session?.workspace && (
            <WorkspaceFiles
              key={session.id}
              sessionId={session.id}
              onClose={() => {
                setFilesOpen(false);
                filesToggle.current?.focus();
              }}
            />
          )}
        </div>
      </main>
      {contextSessionId && (
        <ContextDialog
          key={contextSessionId}
          sessionId={contextSessionId}
          snapshot={sessions.find((session) => session.id === contextSessionId)?.context}
          onClose={() => setContextSessionId(null)}
        />
      )}
      {modelDialogOpen && session && (
        <ModelDialog model={currentModel} onClose={() => setModelDialogOpen(false)}
          onSelect={(model) => changeSessionModel(session.id, model)} />
      )}
      {deleteTarget && (
        <DeleteChatDialog
          title={
            deleteTarget.title === "New session"
              ? "New chat"
              : deleteTarget.title
          }
          onClose={() => setDeleteTarget(null)}
          onDelete={async () => {
            const deleted = await harness.removeSession(deleteTarget.id);
            if (deleted && deleteTarget.id === session?.id) setDraft("");
            return deleted;
          }}
        />
      )}
      {settingsOpen && (
        <SettingsScreen theme={theme} setTheme={setTheme} onClose={() => setSettingsOpen(false)} />
      )}
      {workspaceOpen && (
        <WorkspaceDialog
          newChat={workspaceOpen === "chat"}
          preferences={{
            ...preferences,
            repo: selectedWorkspace ?? currentRepo,
            model: currentModel,
          }}
          onSave={createWorkspace}
          onClose={() => { setWorkspaceOpen(null); setSelectedWorkspace(null); }}
        />
      )}
    </div>
  );
}
