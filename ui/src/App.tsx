import { useEffect, useRef, useState } from "react";
import {
  ArrowDownLeft,
  ArrowRight,
  ChevronDown,
  ChevronRight,
  CircleAlert,
  Code2,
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
import { InteractiveTexture } from "./components/InteractiveTexture";
import { DeleteChatDialog } from "./components/DeleteChatDialog";
import type { Session } from "./types";
import { SLASH_COMMANDS, type SlashCommandName } from "./lib/commands";
import { ContextDialog } from "./components/ContextDialog";
import { ModelDialog } from "./components/ModelDialog";
import { WorkspaceFiles } from "./components/WorkspaceFiles";
import { Composer } from "./components/Composer";
import { Conversation, Mark } from "./components/Conversation";
import { useHarness } from "./hooks/useHarness";
import { readPreferences, repoName, TOOLS, type Preferences } from "./config";
import { isTauri, pickWorkspaceDirectory } from "./desktop";

import { inspectWorkspace, type WorkspaceInspection } from "./api/client";

const suggestions = [
  {
    icon: Folder,
    label: "Get the lay of the land",
    description: "Understand this codebase",
    prompt:
      "Explore this repository. Explain its structure, main components, and how they fit together.",
  },
  {
    icon: FileSearch,
    label: "Find something worth fixing",
    description: "Look for bugs and rough edges",
    prompt:
      "Read the code and identify a concrete bug or edge case. Explain the issue with file evidence; do not change files.",
  },
  {
    icon: GitBranch,
    label: "Take a closer look",
    description: "Understand the latest commit",
    prompt:
      "Explore the code relevant to the latest commit and explain its behavior with file evidence.",
  },
];

function SettingsDialog({
  preferences,
  onSave,
  onClose,
}: {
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
      ref={dialog}
      onCancel={(event) => { event.preventDefault(); if (!saving) onClose(); }}
      onClick={(e) => {
        if (e.target === dialog.current && !saving) onClose();
      }}
    >
      <div className="dialog-heading">
        <div>
          <span className="eyebrow">YOUR ENVIRONMENT</span>
          <h2>A workspace that works for you.</h2>
        </div>
        <button
          className="icon-button"
          onClick={onClose}
          disabled={saving}
          aria-label="Close settings"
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
        <div className="settings-field">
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
        </div>
        <div aria-live="polite">
          {inspecting && <p>Inspecting repository…</p>}
          {inspectionError && <p className="field-error" role="alert">{inspectionError}</p>}
          {currentInspection && <div className="settings-field">
            <p>Repository: {currentInspection.repository_root}</p>
            <p>{currentInspection.head ? `Latest commit: ${currentInspection.head.slice(0, 12)}` : "No commits yet. Create an initial commit, then recheck."}</p>
            <p>{currentInspection.dirty ? "Local changes detected" : "Working tree is clean"}: {currentInspection.staged.length} staged, {currentInspection.unstaged.length} unstaged, {currentInspection.untracked.length} untracked.</p>
            {currentInspection.dirty && <details><summary>Changed files</summary>
              {(["staged", "unstaged", "untracked"] as const).map((kind) => <div key={kind}><strong>{kind}</strong><ul>{currentInspection[kind].map((path) => <li key={path}>{path}</li>)}</ul></div>)}
            </details>}
            <p>A separate working copy will start from this commit. Your source working files stay unchanged. Ignored files are not copied; dependencies are not installed.</p>
            {currentInspection.dirty && <label className="snapshot-confirmation">
              <input type="checkbox" checked={excludeChanges} disabled={saving} onChange={(event) => setExcludeChanges(event.target.checked)} />
              Start from commit {currentInspection.head?.slice(0, 12)} and exclude my staged, unstaged and untracked changes.
            </label>}
          </div>}
          <button type="button" className="secondary-button" disabled={saving || inspecting} onClick={() => { setInspection(null); setExcludeChanges(false); setRecheck((value) => value + 1); }}>Recheck repository</button>
        </div>
        <div className="settings-note">
          <Folder size={15} />
          <p>Starting creates a new chat with its own working copy.</p>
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
  const busy = Boolean(activeRun);
  const empty = !session?.messages.length;
  const currentRepo = session?.source_repo || session?.workspace || preferences.repo;
  const currentModel = session?.model || preferences.model;
  const visibleSessions = sessions.filter((s) =>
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
      ?.setAttribute("content", theme === "dark" ? "#191a19" : "#f7faff");
  }, [theme]);
  useEffect(() => {
    if (searchOpen) searchInput.current?.focus();
  }, [searchOpen]);
  const startNew = () => {
    setSelectedWorkspace(currentRepo);
    setSettingsOpen(true);
    setNavOpen(false);
  };
  useEffect(() => {
    const handle = (e: KeyboardEvent) => {
      if (settingsOpen || deleteTarget) return;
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
        setSettingsOpen(true);
      }
      if (e.key === "Escape") {
        setNavOpen(false);
        setSearchOpen(false);
      }
    };
    window.addEventListener("keydown", handle);
    return () => window.removeEventListener("keydown", handle);
  }, [currentRepo, settingsOpen, deleteTarget]);
  const executeCommand = (name: SlashCommandName) => {
    if (!session || busy) return;
    const commands: Record<SlashCommandName, () => void | Promise<void>> = {
      "/context": () => setContextSessionId(session.id),
      "/clear": async () => {
        if (!window.confirm("Clear all conversation history for this session? This cannot be undone.")) return;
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
      setSettingsOpen(true);
      return;
    }
    setPickingWorkspace(true);
    try {
      const folder = await pickWorkspaceDirectory();
      if (!folder) return;
      setSelectedWorkspace(folder);
      setSettingsOpen(true);
    } finally {
      setPickingWorkspace(false);
    }
  };
  const saveSettings = async (values: Preferences, baseline: string, excludeChanges: boolean) => {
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
    setSettingsOpen(false);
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
              harness<span className="brand-period">.</span>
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
        <button className="workspace-nav" onClick={() => setSettingsOpen(true)}>
          <Folder size={16} />
          <span>{repoName(currentRepo)}</span>
          <ChevronDown size={13} />
        </button>
        <div className="chat-section">
          <div className="sidebar-section-heading">
            <span>Chats</span>
            <span className="chat-count">{sessions.length || "—"}</span>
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
            {!sessions.length && (
              <p className="sidebar-empty">
                A little space for your next idea.
              </p>
            )}
            {sessions.length > 0 && !visibleSessions.length && (
              <p className="sidebar-empty">No matching chats.</p>
            )}
          </div>
        </div>
        <div className="sidebar-bottom">
          <div className="local-note">
            <span
              className={`status-dot ${error ? "offline" : booting ? "connecting" : ""}`}
            />
            <span>
              {booting
                ? "Connecting to your harness"
                : error
                  ? "Connection needs attention"
                  : "Running on your machine"}
            </span>
          </div>
          <div className="sidebar-bottom-row">
            <button
              className="nav-item settings-link"
              onClick={() => setSettingsOpen(true)}
            >
              <Settings2 size={16} />
              <span>Settings</span>
            </button>
            <button
              className="icon-button theme-toggle"
              onClick={() => setTheme(theme === "light" ? "dark" : "light")}
              aria-label={`Switch to ${theme === "light" ? "dark" : "light"} theme`}
              title="Toggle theme"
            >
              {theme === "light" ? <Moon size={15} /> : <Sun size={15} />}
            </button>
          </div>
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
            <Folder size={15} className="muted" />
            <span className="breadcrumb-workspace">
              {repoName(currentRepo)}
            </span>
            <ChevronRight size={12} className="muted" />
            <span className="breadcrumb-chat">
              {empty ? "New chat" : session?.title}
            </span>
            {session?.baseline_sha && <span className="muted" title={`Working copy: ${session.workspace}`}>
              {session.baseline_sha.slice(0, 8)}
            </span>}
          </div>
          {session?.workspace && (
            <div className="topbar-right">
              <button
                ref={filesToggle}
                className="secondary-button workspace-files-toggle"
                aria-expanded={filesOpen}
                aria-controls={filesOpen ? "workspace-files-panel" : undefined}
                aria-label="Workspace files"
                title="Workspace files"
                onClick={() => setFilesOpen((open) => !open)}
              >
                <PanelRight size={16} />
                <span>Files</span>
              </button>
            </div>
          )}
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
              onClick={() => setSettingsOpen(true)}
            >
              Check settings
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
        <div className="session-content">
          <div className={`main-stage ${empty ? "is-empty" : ""}`}>
            <InteractiveTexture />
            {empty && !session?.workspace ? (
              <WelcomeScreen model={currentModel} booting={booting} error={error} onStart={startNew} />
            ) : empty ? (
              <div className="welcome">
                <div className="welcome-inner">
                  <div className="welcome-mark">
                    <Mark />
                  </div>
                  <div className="welcome-eyebrow">
                    <span />
                    YOUR CODE. YOUR CONTEXT.
                  </div>
                  <h1>
                    What should we
                    <br className="mobile-break" /> work on?
                  </h1>
                  <p className="welcome-description">
                    A clear head for your codebase.
                    <br />
                    Explore, understand, and work through the details.
                  </p>
                  {session?.workspace ? <div className="workspace-pill">
                    <Folder size={13} />
                    <span>{repoName(currentRepo)}</span>
                    <span className="pill-divider" />
                    <span className="muted">{session.baseline_sha ? "Session working copy" : "Local workspace"}</span>
                  </div> : <button className="primary-button" onClick={startNew}>
                    <FolderOpen size={14} /> Choose workspace and starting commit
                  </button>}
                  <div className="suggestions">
                    {session?.workspace && suggestions.map(
                      ({ icon: Icon, label, description, prompt }) => (
                        <button
                          className="suggestion-card"
                          key={label}
                          onClick={() => {
                            setDraft(prompt);
                            input.current?.focus();
                          }}
                        >
                          <Icon size={18} strokeWidth={1.5} />
                          <span className="suggestion-label">{label}</span>
                          <span className="suggestion-description">
                            {description}
                          </span>
                          <ArrowDownLeft className="suggestion-arrow" size={14} />
                        </button>
                      ),
                    )}
                  </div>
                </div>
              </div>
            ) : (
              session && <Conversation session={session} run={activeRun} />
            )}
            {(!empty || session?.workspace) && <div className="bottom-zone">
              <Composer
                sessionId={session?.id}
                key={session?.id}
                draft={draft}
                setDraft={setDraft}
                onSend={submit}
                onCommand={executeCommand}
                onDisconnect={harness.disconnect}
                busy={busy}
                disabled={booting || !session?.workspace || pickingWorkspace}
                model={currentModel}
                inputRef={input}
              />
              <div className="environment-strip">
                <span>
                  <Code2 size={12} />
                  Local agent harness
                </span>
                <span className="environment-tools" title={TOOLS.join(", ")}>
                  {session?.workspace ? "4 workspace tools" : "Choose a workspace to start"}
                  <span className="environment-divider">/</span>
                  Ollama
                </span>
                <span className="environment-status" role="status">
                  <span
                    className={`status-dot ${error ? "offline" : booting ? "connecting" : busy ? "busy" : ""}`}
                  />
                  {booting
                    ? "Connecting"
                    : busy
                      ? "Working"
                      : error
                        ? "Offline"
                        : "Ready"}
                </span>
              </div>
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
        <SettingsDialog
          preferences={{
            ...preferences,
            repo: selectedWorkspace ?? currentRepo,
            model: currentModel,
          }}
          onSave={saveSettings}
          onClose={() => { setSettingsOpen(false); setSelectedWorkspace(null); }}
        />
      )}
    </div>
  );
}
