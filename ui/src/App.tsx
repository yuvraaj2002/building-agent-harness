import { WorkspaceSettingsDialog } from "./components/WorkspaceSettingsDialog";
import { useCallback, useEffect, useRef, useState } from "react";
import {
  Bot,
  ArrowRight,
  ChevronRight,
  CircleAlert,
  CircleCheck,
  FileSearch,
  Folder,
  FolderOpen,
  GitBranch,
  PanelLeft,
  PanelRight,
  Plus,
  Search,
  Settings2,
  Sun,
  Moon,
  Terminal,
  X,
} from "lucide-react";
import { WelcomeScreen } from "./components/WelcomeScreen";
import { Landscape } from "./components/Landscape";
import { DeleteChatDialog } from "./components/DeleteChatDialog";
import type { Session } from "./types";
import { SLASH_COMMANDS, type SlashCommandName } from "./lib/commands";
import { ContextDialog } from "./components/ContextDialog";
import { SettingsScreen } from "./components/SettingsScreen";
import { ToolApprovalCard } from "./components/ToolApprovalCard";
import { WorkspaceAgents } from "./components/WorkspaceAgents";
import { WorkspaceFiles } from "./components/WorkspaceFiles";
import { WorkspaceTerminal } from "./components/WorkspaceTerminal";
import { WorkspaceList } from "./components/WorkspaceList";
import { readCollapsedWorkspaces, saveCollapsedWorkspaces } from "./lib/workspaceCollapse";
import { Composer } from "./components/Composer";
import { Conversation } from "./components/Conversation";
import { useHarness } from "./hooks/useHarness";
import { useTheme } from "./hooks/useTheme";
import { readPreferences, repoName, type ModelCatalog, type Preferences } from "./config";
import { useModelCatalog } from "./hooks/useModelCatalog";
import { isTauri, pickWorkspaceDirectory } from "./desktop";
import type { KeyProvider } from "./api/client";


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
  catalog,
  initialError = "",
  onSave,
  onClose,
}: {
  newChat: boolean;
  preferences: Preferences;
  catalog: ModelCatalog;
  initialError?: string;
  onSave: (prefs: Preferences) => Promise<void>;
  onClose: () => void;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [values, setValues] = useState(preferences);

  const [saving, setSaving] = useState(false);
  const [picking, setPicking] = useState(false);
  const [error, setError] = useState(initialError);
  const locked = saving || picking;
  const desktop = isTauri();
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
      onCancel={(event) => { event.preventDefault(); if (!locked) onClose(); }}
      onClick={(e) => {
        if (e.target === dialog.current && !locked) onClose();
      }}
    >
      <div className="dialog-heading">
        <div>
          <h2>{newChat ? "New chat" : "Set up a workspace"}</h2>
        </div>
        <button
          className="icon-button"
          onClick={onClose}
          disabled={locked}
          aria-label="Close workspace setup"
        >
          <X size={18} />
        </button>
      </div>
      <form
        onSubmit={(e) => {
          e.preventDefault();
          if (locked || !values.repo.trim()) return;
          setSaving(true);
          setError("");
          void onSave({ ...values, repo: newChat ? values.repo : values.repo.trim() })
            .catch((err: unknown) =>
              setError(err instanceof Error ? err.message : String(err)),
            )
            .finally(() => setSaving(false));
        }}
      >
        {!newChat && <div className="settings-field">
          <label htmlFor="workspace-path">Workspace path</label>
          <div className="workspace-path-row">
            <input
              id="workspace-path"
              aria-label="Workspace path"
              autoFocus
              required
              disabled={locked}
              value={values.repo}
              onChange={(e) => { setValues({ ...values, repo: e.target.value }); setError(""); }}
              placeholder="/path/to/your/project"
            />
            {desktop && (
              <button
                type="button"
                className="secondary-button"
                disabled={locked}
                onClick={() => {
                  setPicking(true);
                  setError("");
                  void pickWorkspaceDirectory()
                    .then(async (folder) => {
                      if (!folder) return;
                      setValues((current) => ({ ...current, repo: folder }));
                      setSaving(true);
                      try {
                        await onSave({ ...values, repo: folder });
                      } finally {
                        setSaving(false);
                      }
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
        </div>}
        <div className="settings-field">
          <label htmlFor="workspace-model">Model</label>
          <select id="workspace-model" value={values.model} disabled={locked}
            onChange={event => {
              const model = catalog.providers.flatMap(item => item.models).find(option => option.modelId === event.target.value);
              if (model) setValues(current => ({ ...current, model: model.modelId, provider: model.provider }));
            }}>
            {catalog.providers.map(provider => <optgroup key={provider.provider} label={`${provider.displayName}${provider.status === "not_configured" ? " · configuration required" : provider.status === "offline" ? " · unavailable" : ""}`}>
              {provider.models.map(model => <option key={`${model.provider}:${model.modelId}`} value={model.modelId} disabled={!model.available && model.provider !== "ollama"}>{model.displayName} ({model.modelId})</option>)}
            </optgroup>)}
          </select>
          <small>Provider: {values.provider}. Configure unavailable providers in Settings → Providers.</small>
        </div>
        {error && (
          <p className="field-error" role="alert">
            {error}
          </p>
        )}
        <div className="dialog-footer">
          <button type="button" className="secondary-button" disabled={locked} onClick={onClose}>
            Cancel
          </button>
          <button className="primary-button" disabled={locked || !values.repo.trim()}>
            {saving ? "Starting…" : "Start in this folder"}
            <ArrowRight size={14} />
          </button>
        </div>
      </form>
    </dialog>
  );
}

export default function App() {
  const { theme, setTheme } = useTheme();
  const [zoomPercent, setZoomPercent] = useState<number>();

  useEffect(() => {
    const handleZoom = (event: Event) => {
      setZoomPercent((event as CustomEvent<number>).detail);
      window.setTimeout(() => setZoomPercent(undefined), 2000);
    };
    window.addEventListener("harness:zoom", handleZoom);
    return () => window.removeEventListener("harness:zoom", handleZoom);
  }, []);
  const [preferences, setPreferences] = useState(readPreferences);
  const modelCatalog = useModelCatalog();
  const [drafts, setDrafts] = useState<Record<string, string>>(() => {
    try { return JSON.parse(localStorage.getItem("harness.drafts") || "{}"); } catch { return {}; }
  });
  const [contextSessionId, setContextSessionId] = useState<string | null>(null);
  const [modelDialogOpen, setModelDialogOpen] = useState(false);
  const [navOpen, setNavOpen] = useState(false);
  const [sidebarHidden, setSidebarHidden] = useState(false);
  const [filesOpen, setFilesOpen] = useState(false);
  const [terminalOpen, setTerminalOpen] = useState(false);
  const [agentsOpen, setAgentsOpen] = useState(false);
  const filesToggle = useRef<HTMLButtonElement>(null);
  const terminalToggle = useRef<HTMLButtonElement>(null);
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [settingsSession, setSettingsSession] = useState<Session | null>(null);
  const [workspaceSettingsPath, setWorkspaceSettingsPath] = useState<string | null>(null);
  const [workspaceDialog, setWorkspaceDialog] = useState<{
    kind: "setup" | "chat";
    path?: string;
    error?: string;
  } | null>(null);
  const [collapsedWorkspaces, setCollapsedWorkspaces] = useState<Set<string>>(readCollapsedWorkspaces);
  const [deleteTarget, setDeleteTarget] = useState<Session | null>(null);
  const [deleteWorkspaceTarget, setDeleteWorkspaceTarget] = useState<string | null>(null);
  const [pickingWorkspace, setPickingWorkspace] = useState(false);
  const [search, setSearch] = useState("");
  const [searchOpen, setSearchOpen] = useState(false);
  const input = useRef<HTMLDivElement>(null);
  const searchInput = useRef<HTMLInputElement>(null);
  const harness = useHarness();
  const {
    sessions,
    activeSession: session,
    activeRun,
    activeApproval,
    runs,
    booting,
    error,
    newSession,
    changeSessionModel,
    send,
  } = harness;
  const { compactionResult, dismissCompaction } = harness;
  const busy = Boolean(activeRun);
  const canSteer = Boolean(activeRun?.runId);
  const steerMessage = session ? harness.steers[session.id] : undefined;
  const draftKey = session?.id ?? "new";
  const draftInput = drafts[draftKey] ?? "";
  const setDraftInput = (value: string) => setDrafts(current => ({...current, [draftKey]: value}));
  useEffect(() => {
    try { localStorage.setItem("harness.drafts", JSON.stringify(drafts)); } catch { /* optional */ }
  }, [drafts]);
  const restoredSteer = !draftInput && steerMessage?.status === "Unsent" ? steerMessage : undefined;
  const pendingSteer = restoredSteer ? undefined : steerMessage;
  const draft = restoredSteer?.text ?? draftInput;
  const setDraft = (value: string) => {
    if (restoredSteer && session) harness.dismissSteer(session.id);
    setDraftInput(value);
  };
  const canManageSteer = canSteer && pendingSteer?.status === "Pending";
  const canDismissSteer = pendingSteer?.status === "Unsent"
    || (pendingSteer?.status === "Delivery unknown" && !canSteer);
  const texture = useRef<HTMLDivElement>(null);
  const empty = !session?.messages.length;
  const currentRepo = session?.workspace || preferences.repo;
  const currentModel = session?.model || preferences.model;
  const chatSessions = sessions.filter((item) => item.workspace || item.messages.length);

  useEffect(() => {
    saveCollapsedWorkspaces(collapsedWorkspaces);
  }, [collapsedWorkspaces]);

  const expandWorkspace = useCallback((workspace?: string) => {
    if (!workspace) return;
    setCollapsedWorkspaces((current) => {
      if (!current.has(workspace)) return current;
      const next = new Set(current);
      next.delete(workspace);
      return next;
    });
  }, []);

  const toggleWorkspace = useCallback((workspace: string) => {
    setCollapsedWorkspaces((current) => {
      const next = new Set(current);
      if (next.has(workspace)) next.delete(workspace);
      else next.add(workspace);
      return next;
    });
  }, []);

  useEffect(() => {
    if (searchOpen) searchInput.current?.focus();
  }, [searchOpen]);
  const openNewChat = useCallback((workspace?: string) => {
    const target = workspace ?? currentRepo;
    setWorkspaceDialog(target ? { kind: "chat", path: target } : { kind: "setup" });
    setNavOpen(false);
    expandWorkspace(target);
  }, [currentRepo, expandWorkspace]);
  const startNew = () => openNewChat();
  useEffect(() => {
    const handle = (e: KeyboardEvent) => {
      if (settingsSession || workspaceSettingsPath || settingsOpen || workspaceDialog || pickingWorkspace || deleteTarget || deleteWorkspaceTarget || modelDialogOpen || contextSessionId) return;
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
        openNewChat();
      }
      if (e.key === "Escape") {
        setNavOpen(false);
        if (!navOpen && !searchOpen) setFilesOpen(false);
        setSearchOpen(false);
      }
    };
    window.addEventListener("keydown", handle);
    return () => window.removeEventListener("keydown", handle);
  }, [openNewChat, settingsSession, workspaceSettingsPath, settingsOpen, workspaceDialog, pickingWorkspace, deleteTarget, deleteWorkspaceTarget, modelDialogOpen, contextSessionId, navOpen, searchOpen]);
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
  const submit = (skillNames?: string[]) => {
    const text = draft.trim();
    if (!text || !session) return;
    if (busy) {
      if (canSteer && !pendingSteer && harness.steer(session.id, text)) setDraftInput("");
      return;
    }
    const command = SLASH_COMMANDS.find((entry) => entry.name === text.toLowerCase());
    if (command) {
      executeCommand(command.name);
      return;
    }
    if (!session.workspace) return;
    const submitted = draft;
    const key = draftKey;
    void send(submitted, skillNames, () => setDrafts(current =>
      current[key] === submitted ? {...current, [key]: ""} : current));
  };
  const createWorkspace = async (values: Preferences) => {
    const path = await newSession({
      workspace_path: values.repo,
      provider: values.provider,
      model: values.model,
    });
    const updated = { ...values, repo: path };
    expandWorkspace(path);
    setDraft("");
    setPreferences(updated);
    try {
      localStorage.setItem("harness.preferences", JSON.stringify(updated));
    } catch {
      /* optional */
    }
    setWorkspaceDialog(null);
  };
  const chooseWorkspace = async () => {
    if (booting || pickingWorkspace) return;
    if (!isTauri()) {
      setWorkspaceDialog({ kind: "setup" });
      return;
    }
    setPickingWorkspace(true);
    let folder: string | null = null;
    try {
      folder = await pickWorkspaceDirectory();
      if (!folder) return;
      await createWorkspace({ ...preferences, repo: folder });
    } catch (cause) {
      setWorkspaceDialog({
        kind: "setup",
        path: folder ?? undefined,
        error: cause instanceof Error ? cause.message : String(cause),
      });
    } finally {
      setPickingWorkspace(false);
    }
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
            <img className="brand-mark" src="/mascot-icon.png" alt="" aria-hidden="true" />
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
            disabled={booting || pickingWorkspace}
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
          <span>Workspaces</span>
          <button
            className="icon-button"
            onClick={() => void chooseWorkspace()}
            disabled={booting || pickingWorkspace}
            aria-label="Add workspace"
            title="Add workspace"
          >
            <Plus size={13} />
          </button>
        </div>
        <div className="chat-section">
          <WorkspaceList
            sessions={chatSessions}
            activeSessionId={session?.id}
            runs={runs}
            search={search}
            collapsed={collapsedWorkspaces}
            deleteDisabled={pickingWorkspace}
            onSelect={(id) => {
              const picked = sessions.find((item) => item.id === id);
              expandWorkspace(picked?.workspace);
              harness.selectSession(id);
              setNavOpen(false);
            }}
            onDelete={setDeleteTarget}
            onDeleteWorkspace={setDeleteWorkspaceTarget}
            onSessionSettings={chat => { setSettingsSession(chat); setNavOpen(false); }}
            onWorkspaceSettings={path => { setWorkspaceSettingsPath(path); setNavOpen(false); }}
            onNewChat={(workspace) => openNewChat(workspace)}
            onToggle={toggleWorkspace}
            workspacePaths={harness.workspacePaths}
            cursors={harness.cursors}
            paging={harness.paging}
            onLoadMore={path => void harness.loadMore(path)}
          />
        </div>
        <div className="sidebar-bottom">
          <div className="sidebar-appearance">
            <span>Appearance</span>
            <div className="theme-picker" role="group" aria-label="Color theme">
              <button type="button" aria-label="Light theme" title="Light theme" aria-pressed={theme === "light"}
                onClick={() => setTheme("light")}><Sun size={15} /></button>
              <button type="button" aria-label="Dark theme" title="Dark theme" aria-pressed={theme === "dark"}
                onClick={() => setTheme("dark")}><Moon size={15} /></button>
            </div>
          </div>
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
            {zoomPercent !== undefined && <div className="zoom-indicator" role="status">{zoomPercent}%</div>}
            {session?.workspace && (
              <>
                <button className="workspace-files-toggle" aria-haspopup="dialog" aria-label="Workspace agents"
                  title="Workspace agents" onClick={() => setAgentsOpen(true)}>
                  <Bot size={16} /><span>Agents</span>
                </button>
                <button
                  ref={filesToggle}
                  className="workspace-files-toggle"
                  aria-expanded={filesOpen}
                  aria-controls={filesOpen ? "workspace-files-panel" : undefined}
                  aria-label="Workspace files"
                  title="Workspace files"
                  onClick={() => {
                    setFilesOpen((open) => {
                      if (!open) setTerminalOpen(false);
                      return !open;
                    });
                  }}
                >
                  <PanelRight size={16} />
                  <span>Files</span>
                </button>
                <button
                  ref={terminalToggle}
                  className="workspace-files-toggle"
                  aria-expanded={terminalOpen}
                  aria-controls={terminalOpen ? "workspace-terminal-panel" : undefined}
                  aria-label="Workspace terminal"
                  title="Workspace terminal"
                  onClick={() => {
                    setTerminalOpen((open) => {
                      if (!open) setFilesOpen(false);
                      return !open;
                    });
                  }}
                >
                  <Terminal size={16} />
                  <span>Terminal</span>
                </button>
              </>
            )}
          </div>
        </header>
        {agentsOpen && session?.workspace && (
          <WorkspaceAgents key={session.id} workspace={currentRepo ?? session.workspace}
            onClose={() => setAgentsOpen(false)} />
        )}
        {error && (
          <div className="connection-banner" role="alert">
            <CircleAlert size={16} />
            <div>
              <strong>Action needs attention</strong>
              <span>{error}</span>
            </div>
            <button
              className="secondary-button"
              onClick={harness.retry}
            >
              Retry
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
            {harness.loadingSession === session?.id ? (
              <div className="welcome" role="status">Loading conversation…</div>
            ) : empty && !session?.workspace ? (
              <WelcomeScreen booting={booting} onStart={chooseWorkspace} />
            ) : empty ? (
              <div className="welcome">
                <Landscape />
                <h1>What are we building?</h1>
              </div>
            ) : (
              session && <Conversation key={session.id} session={session} run={activeRun} />
            )}
            {(!empty || session?.workspace) && <div className="bottom-zone">
              {session && activeApproval && (
                <ToolApprovalCard key={activeApproval.id} prompt={activeApproval}
                  onDecision={decision => void harness.decideApproval(session.id, activeApproval.runId, activeApproval.id, decision)} />
              )}
              {session && harness.saving[session.id] && <p role="status">Saving model…</p>}
              <Composer
                sessionId={session?.id}
                key={session?.id}
                draft={draft}
                setDraft={setDraft}
                onSend={submit}
                onCommand={executeCommand}
                onDisconnect={harness.canDisconnect ? harness.disconnect : undefined}
                busy={busy}
                canSteer={canSteer}
                pendingSteer={session && pendingSteer ? {
                  text: pendingSteer.text,
                  status: pendingSteer.status,
                  active: !canDismissSteer,
                  onDelete: canManageSteer ? () => void harness.changeSteer(session.id, "delete")
                    : canDismissSteer ? () => harness.dismissSteer(session.id) : undefined,
                  onEdit: canManageSteer ? () => harness.editSteer(session.id, pendingSteer.text)
                    : canDismissSteer && !draft.trim() ? () => {
                      harness.dismissSteer(session.id);
                      setDraftInput(pendingSteer.text);
                      input.current?.focus();
                    } : undefined,
                  edit: canManageSteer && pendingSteer.edit !== undefined ? {
                    value: pendingSteer.edit,
                    onChange: (value) => harness.editSteer(session.id, value),
                    onCancel: () => harness.editSteer(session.id),
                    onSave: () => void harness.changeSteer(session.id, "put"),
                  } : undefined,
                } : undefined}
                disabled={booting || !session?.workspace || pickingWorkspace || harness.loadingSession === session?.id || Boolean(harness.saving[session?.id ?? ""])}
                model={currentModel}
                context={session?.context}
                onContextClick={session ? () => setContextSessionId(session.id) : undefined}
                onModelClick={() => setModelDialogOpen(current => !current)}
                modelPickerOpen={modelDialogOpen}
                modelProvider={session?.provider}
                modelCatalog={modelCatalog}
                onModelSelect={(model, provider) => session ? changeSessionModel(session.id, model, provider as KeyProvider) : Promise.resolve(false)}
                onModelClose={() => setModelDialogOpen(false)}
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
          {terminalOpen && session?.workspace && (
            <WorkspaceTerminal
              key={session.id}
              sessionId={session.id}
              onClose={() => {
                setTerminalOpen(false);
                terminalToggle.current?.focus();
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
            if (deleted && deleteTarget.id === session?.id) setDraftInput("");
            return deleted;
          }}
        />
      )}
      {deleteWorkspaceTarget && (
        <DeleteChatDialog
          kind="workspace"
          title={deleteWorkspaceTarget}
          onClose={() => setDeleteWorkspaceTarget(null)}
          onDelete={async () => {
            const deleted = await harness.removeWorkspace(deleteWorkspaceTarget);
            if (deleted && session?.workspace === deleteWorkspaceTarget) setDraftInput("");
            if (deleted && preferences.repo === deleteWorkspaceTarget) {
              const updated = { ...preferences, repo: "" };
              setPreferences(updated);
              try { localStorage.setItem("harness.preferences", JSON.stringify(updated)); } catch { /* optional */ }
            }
            return deleted;
          }}
        />
      )}
      {settingsOpen && (
        <SettingsScreen onClose={() => setSettingsOpen(false)} />
      )}
      {settingsSession?.workspace && (
        <WorkspaceSettingsDialog key={settingsSession.id} workspacePath={settingsSession.workspace}
          workspaceId={harness.workspaceIds.get(settingsSession.workspace)}
          sessionId={settingsSession.id} sessionTitle={settingsSession.title}
          running={Boolean(runs[settingsSession.id])}
          onRegister={harness.rememberWorkspace} onClose={() => setSettingsSession(null)} />
      )}
      {workspaceSettingsPath && (
        <WorkspaceSettingsDialog workspacePath={workspaceSettingsPath}
          workspaceId={harness.workspaceIds.get(workspaceSettingsPath)}
          onRegister={harness.rememberWorkspace} onClose={() => setWorkspaceSettingsPath(null)} />
      )}
      {workspaceDialog && (
        <WorkspaceDialog
          newChat={workspaceDialog.kind === "chat"}
          preferences={{ ...preferences, repo: workspaceDialog.path ?? currentRepo }}
          catalog={modelCatalog}
          initialError={workspaceDialog.error}
          onSave={createWorkspace}
          onClose={() => setWorkspaceDialog(null)}
        />
      )}
    </div>
  );
}
