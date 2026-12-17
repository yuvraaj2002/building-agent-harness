import { useCallback, useEffect, useRef, useState } from "react";
import {
  Bot,
  GitCommitHorizontal,
  ArrowRight,
  ChevronRight,
  CircleAlert,
  CircleCheck,
  FileSearch,
  Folder,
  FolderOpen,
  GitBranch,
  Moon,
  PanelLeft,
  PanelRight,
  Plus,
  Search,
  Settings2,
  Sun,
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
import { WorkspaceAgents } from "./components/WorkspaceAgents";
import { WorkspaceFiles } from "./components/WorkspaceFiles";
import { WorkspaceList } from "./components/WorkspaceList";
import { readCollapsedWorkspaces, saveCollapsedWorkspaces } from "./lib/workspaceCollapse";
import { Composer } from "./components/Composer";
import { Conversation } from "./components/Conversation";
import { useHarness } from "./hooks/useHarness";
import { GROQ_MODELS, readPreferences, repoName, type Preferences } from "./config";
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
  onSave: (prefs: Preferences, groqModel: string) => Promise<void>;
  onClose: () => void;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [values, setValues] = useState(preferences);
  const [groqModel, setGroqModel] = useState("");

  const [saving, setSaving] = useState(false);
  const [picking, setPicking] = useState(false);
  const [error, setError] = useState("");
  const desktop = isTauri();
  const [inspection, setInspection] = useState<WorkspaceInspection | null>(null);
  const [inspectionError, setInspectionError] = useState("");
  const [inspecting, setInspecting] = useState(false);
  const [inspectionPath, setInspectionPath] = useState("");
  const currentInspection = inspectionPath === values.repo.trim() ? inspection : null;
  useEffect(() => {
    let active = true;
    const timer = window.setTimeout(() => {
      setInspection(null);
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
  }, [values.repo]);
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
          if (saving || !currentInspection || inspecting) return;
          setSaving(true);
          setError("");
          void onSave({ ...values, repo: currentInspection.path }, groqModel)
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
                    .then(async (folder) => {
                      if (!folder) return;
                      setValues((current) => ({ ...current, repo: folder }));
                      const result = await inspectWorkspace(folder);
                      setSaving(true);
                      try {
                        await onSave({ ...values, repo: result.path }, groqModel);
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
        </div></>}
        <div className="settings-field">
          <label htmlFor="workspace-model">Model</label>
          <select id="workspace-model" value={groqModel} disabled={saving}
            onChange={event => setGroqModel(event.target.value)}>
            <option value="">Backend default</option>
            <optgroup label="Groq">
              {GROQ_MODELS.map(model => <option key={model.id} value={model.id}>{model.label}</option>)}
            </optgroup>
          </select>
          {groqModel && <small>Groq uses the API key configured in Settings → Providers.</small>}
        </div>
        <div className="inspection" aria-live="polite">
          {inspecting && <p>Inspecting folder…</p>}
          {inspectionError && <p className="field-error" role="alert">{inspectionError}</p>}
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
          <button className="primary-button" disabled={saving || inspecting || !currentInspection}>
            {saving ? "Starting…" : "Start in this folder"}
            <ArrowRight size={14} />
          </button>
        </div>
      </form>
    </dialog>
  );
}

export default function App() {
  const [preferences, setPreferences] = useState(readPreferences);
  const [draftInput, setDraftInput] = useState("");
  const [contextSessionId, setContextSessionId] = useState<string | null>(null);
  const [modelDialogOpen, setModelDialogOpen] = useState(false);
  const [navOpen, setNavOpen] = useState(false);
  const [sidebarHidden, setSidebarHidden] = useState(false);
  const [filesOpen, setFilesOpen] = useState(false);
  const [agentsOpen, setAgentsOpen] = useState(false);
  const filesToggle = useRef<HTMLButtonElement>(null);
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [workspaceOpen, setWorkspaceOpen] = useState<"setup" | "chat" | null>(null);
  const [selectedWorkspace, setSelectedWorkspace] = useState<string | null>(null);
  const [collapsedWorkspaces, setCollapsedWorkspaces] = useState<Set<string>>(readCollapsedWorkspaces);
  const [deleteTarget, setDeleteTarget] = useState<Session | null>(null);
  const [deleteWorkspaceTarget, setDeleteWorkspaceTarget] = useState<string | null>(null);
  const [pickingWorkspace, setPickingWorkspace] = useState(false);
  const [search, setSearch] = useState("");
  const [searchOpen, setSearchOpen] = useState(false);
  const [theme, setTheme] = useState(
    () => document.documentElement.dataset.theme || "light",
  );
  const input = useRef<HTMLDivElement>(null);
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
  const canSteer = Boolean(activeRun?.runId);
  const steerMessage = session ? harness.steers[session.id] : undefined;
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
  const currentRepo = session?.source_repo || session?.workspace || preferences.repo;
  const currentModel = session?.model || preferences.model;
  const chatSessions = sessions.filter((item) => item.workspace || item.messages.length);
  const managedWorkspace = Boolean(
    session?.source_repo && session.baseline_sha && session.workspace && session.workspace !== session.source_repo,
  );
  const access = !session?.workspace ? "No workspace" : managedWorkspace ? "Full access" : "Read only";
  const accessTitle = !session?.workspace
    ? "Choose a workspace to start."
    : managedWorkspace
      ? "Tools can edit files and run configured checks inside the session worktree."
      : "Read-only tools for this workspace.";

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
  const openNewChat = useCallback((workspace?: string) => {
    const target = workspace ?? currentRepo;
    setSelectedWorkspace(target || null);
    setWorkspaceOpen(target ? "chat" : "setup");
    setNavOpen(false);
    expandWorkspace(target);
  }, [currentRepo, expandWorkspace]);
  const startNew = () => openNewChat();
  useEffect(() => {
    const handle = (e: KeyboardEvent) => {
      if (settingsOpen || workspaceOpen || deleteTarget || deleteWorkspaceTarget || modelDialogOpen || contextSessionId) return;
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
  }, [openNewChat, settingsOpen, workspaceOpen, deleteTarget, deleteWorkspaceTarget, modelDialogOpen, contextSessionId, navOpen, searchOpen]);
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
    void send(draft, skillNames);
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
      try {
        const inspection = await inspectWorkspace(folder);
        await createWorkspace({ ...preferences, repo: inspection.path }, "");
      } catch {
        setSelectedWorkspace(folder);
        setWorkspaceOpen("setup");
      }
    } finally {
      setPickingWorkspace(false);
    }
  };
  const createWorkspace = async (values: Preferences, groqModel: string) => {
    if (!(await newSession({
      repo: values.repo,
      ...(groqModel ? { provider: "groq", model: groqModel } : {}),
    }))) throw new Error("Could not create the session. Check the connection and recheck the repository before retrying.");
    expandWorkspace(values.repo);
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
          <span>Workspaces</span>
          <button
            className="icon-button"
            onClick={() => void chooseWorkspace()}
            disabled={pickingWorkspace}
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
              expandWorkspace(picked?.source_repo || picked?.workspace);
              harness.selectSession(id);
              setDraftInput("");
              setNavOpen(false);
            }}
            onDelete={setDeleteTarget}
            onDeleteWorkspace={setDeleteWorkspaceTarget}
            onNewChat={(workspace) => openNewChat(workspace)}
            onToggle={toggleWorkspace}
          />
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
                {session.baseline_sha && (
                  <span className="working-copy topbar-commit" title={`Base commit ${session.baseline_sha}`}>
                    <GitCommitHorizontal size={13} /> <code>{session.baseline_sha.slice(0, 8)}</code>
                  </span>
                )}
              </>
            ) : <span className="breadcrumb-workspace">Workspace setup</span>}
          </div>
          <div className="topbar-right">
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
        {agentsOpen && session?.workspace && (
          <WorkspaceAgents key={session.id} workspace={currentRepo ?? session.workspace}
            onClose={() => setAgentsOpen(false)} />
        )}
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
                disabled={booting || !session?.workspace || pickingWorkspace}
                model={currentModel}
                access={access}
                accessTitle={accessTitle}
                context={session?.context}
                onContextClick={session ? () => setContextSessionId(session.id) : undefined}
                onModelClick={() => setModelDialogOpen(true)}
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
        <ModelDialog model={currentModel} provider={session.provider} onClose={() => setModelDialogOpen(false)}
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
            if (deleted && (session?.source_repo || session?.workspace) === deleteWorkspaceTarget) setDraftInput("");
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
        <SettingsScreen theme={theme} setTheme={setTheme} access={access} accessTitle={accessTitle}
          onClose={() => setSettingsOpen(false)} />
      )}
      {workspaceOpen && (
        <WorkspaceDialog
          newChat={workspaceOpen === "chat"}
          preferences={{
            ...preferences,
            repo: selectedWorkspace ?? currentRepo,
          }}
          onSave={createWorkspace}
          onClose={() => { setWorkspaceOpen(null); setSelectedWorkspace(null); }}
        />
      )}
    </div>
  );
}
