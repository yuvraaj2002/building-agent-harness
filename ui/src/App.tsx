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
  GitBranch,
  MessageSquare,
  Moon,
  PanelLeft,
  Plus,
  Search,
  Settings2,
  SlidersHorizontal,
  Sun,
  Trash2,
  X,
} from "lucide-react";
import { DeleteChatDialog } from "./components/DeleteChatDialog";
import type { Session } from "./types";
import { Composer } from "./components/Composer";
import { Conversation, Mark } from "./components/Conversation";
import { useHarness } from "./hooks/useHarness";
import { readPreferences, repoName, TOOLS, type Preferences } from "./config";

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
    description: "Review your local changes",
    prompt:
      "Inspect the current git diff and review the changes for correctness, potential bugs, and missing tests.",
  },
];

function SettingsDialog({
  preferences,
  onSave,
  onClose,
}: {
  preferences: Preferences;
  onSave: (prefs: Preferences) => Promise<void>;
  onClose: () => void;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [values, setValues] = useState(preferences);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  useEffect(() => {
    const el = dialog.current;
    el?.showModal();
    return () => el?.close();
  }, []);
  return (
    <dialog
      className="settings-dialog"
      ref={dialog}
      onCancel={onClose}
      onClick={(e) => {
        if (e.target === dialog.current) onClose();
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
          aria-label="Close settings"
        >
          <X size={18} />
        </button>
      </div>
      <form
        onSubmit={(e) => {
          e.preventDefault();
          setSaving(true);
          setError("");
          void onSave(values)
            .catch((err: unknown) =>
              setError(err instanceof Error ? err.message : String(err)),
            )
            .finally(() => setSaving(false));
        }}
      >
        <label>
          Workspace path
          <input
            aria-label="Workspace path"
            autoFocus
            required
            value={values.repo}
            onChange={(e) => setValues({ ...values, repo: e.target.value })}
            placeholder="/path/to/your/project"
          />
          <small>A local directory accessible to the harness server.</small>
        </label>
        <div className="settings-row">
          <label>
            Model steps
            <input
              aria-label="Model steps"
              required
              type="number"
              min="1"
              step="1"
              value={values.maxSteps}
              onChange={(e) =>
                setValues({ ...values, maxSteps: Number(e.target.value) })
              }
            />
          </label>
          <label>
            Run deadline (seconds)
            <input
              aria-label="Run deadline (seconds)"
              required
              type="number"
              min="0.1"
              step="any"
              value={values.maxRunSeconds}
              onChange={(e) =>
                setValues({ ...values, maxRunSeconds: Number(e.target.value) })
              }
            />
          </label>
        </div>
        <div className="settings-note">
          <SlidersHorizontal size={15} />
          <p>
            Budgets apply to each message. Changing the workspace opens a new
            chat. In-flight tools may finish after a deadline.
          </p>
        </div>
        {error && (
          <p className="field-error" role="alert">
            {error}
          </p>
        )}
        <div className="dialog-footer">
          <button type="button" className="secondary-button" onClick={onClose}>
            Cancel
          </button>
          <button className="primary-button" disabled={saving}>
            {saving ? "Connecting…" : "Save settings"}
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
  const [navOpen, setNavOpen] = useState(false);
  const [sidebarHidden, setSidebarHidden] = useState(false);
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [deleteTarget, setDeleteTarget] = useState<Session | null>(null);
  const [modelChanging, setModelChanging] = useState(false);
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
    send,
  } = harness;
  const busy = Boolean(activeRun);
  const empty = !session?.messages.length;
  const currentRepo = session?.workspace || preferences.repo;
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
      ?.setAttribute("content", theme === "dark" ? "#191a19" : "#fcfbf9");
  }, [theme]);
  useEffect(() => {
    if (searchOpen) searchInput.current?.focus();
  }, [searchOpen]);
  const startNew = async () => {
    if (
      await newSession({ repo: preferences.repo, model: preferences.model })
    ) {
      setDraft("");
      setNavOpen(false);
      input.current?.focus();
    }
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
        void newSession({ repo: preferences.repo, model: preferences.model });
        setDraft("");
      }
      if (e.key === "Escape") {
        setNavOpen(false);
        setSearchOpen(false);
      }
    };
    window.addEventListener("keydown", handle);
    return () => window.removeEventListener("keydown", handle);
  }, [newSession, preferences, settingsOpen, deleteTarget]);
  const submit = () => {
    if (!draft.trim() || busy || !session) return;
    void send(draft, preferences);
    setDraft("");
  };
  const changeModel = async (model: string) => {
    if (model === currentModel || busy || modelChanging) return;
    setModelChanging(true);
    try {
      // The API binds a model at session creation. Preserve the draft and run
      // budgets, and use a new session for the selected model.
      if (await newSession({ repo: currentRepo, model })) {
        const next = { ...preferences, model };
        setPreferences(next);
        try {
          localStorage.setItem("harness.preferences", JSON.stringify(next));
        } catch {
          /* optional */
        }
      }
    } finally {
      setModelChanging(false);
    }
  };

  const saveSettings = async (values: Preferences) => {
    if (values.repo.trim() !== currentRepo || !session) {
      if (
        !(await newSession({
          repo: values.repo.trim(),
          model: values.model.trim(),
        }))
      )
        throw new Error(
          "Could not connect. Check the workspace path and server.",
        );
      setDraft("");
    }
    setPreferences(values);
    try {
      localStorage.setItem("harness.preferences", JSON.stringify(values));
    } catch {
      /* optional */
    }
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
            onClick={() => setSettingsOpen(true)}
            aria-label="Change workspace"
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
                  disabled={Boolean(runs[chat.id]) || modelChanging}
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
          </div>
          <div className="topbar-right">
            <span className="read-only-badge">
              <span />
              Read-only
            </span>
            <button
              className="icon-button"
              aria-label="Open run settings"
              title="Run settings"
              onClick={() => setSettingsOpen(true)}
            >
              <SlidersHorizontal size={16} />
            </button>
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
        <div className={`main-stage ${empty ? "is-empty" : ""}`}>
          {empty ? (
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
                <div className="workspace-pill">
                  <Folder size={13} />
                  <span>{repoName(currentRepo)}</span>
                  <span className="pill-divider" />
                  <span className="muted">Local workspace</span>
                </div>
                <div className="suggestions">
                  {suggestions.map(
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
          <div className="bottom-zone">
            <Composer
              draft={draft}
              setDraft={setDraft}
              onSend={submit}
              onDisconnect={harness.disconnect}
              busy={busy}
              disabled={booting || !session || modelChanging}
              model={currentModel}
              session={session}
              repo={currentRepo}
              maxSteps={preferences.maxSteps}
              maxRunSeconds={preferences.maxRunSeconds}
              onModelChange={(model) => void changeModel(model)}
              inputRef={input}
            />
            <div className="environment-strip">
              <span>
                <Code2 size={12} />
                Local agent harness
              </span>
              <span className="environment-tools" title={TOOLS.join(", ")}>
                4 workspace tools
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
          </div>
        </div>
      </main>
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
            repo: currentRepo,
            model: currentModel,
          }}
          onSave={saveSettings}
          onClose={() => setSettingsOpen(false)}
        />
      )}
    </div>
  );
}
