import { WorkspaceSettingsDialog } from "./components/settings/WorkspaceSettingsDialog";
import type { WorkspaceSettingsSection } from "./components/settings/WorkspaceSettingsPanel";
import { useCallback, useEffect, useRef, useState } from "react";
import {
  ArrowRight,
  ChevronRight,
  CircleAlert,
  CircleCheck,
  FileSearch,
  Folder,
  FolderGit2,
  FolderOpen,
  GitBranch,
  PanelLeft,
  PanelRight,
  Plus,
  Search,
  Settings2,
  Sun,
  Moon,
  X,
} from "lucide-react";
import { WelcomeScreen } from "./components/common/WelcomeScreen";
import { Landscape } from "./components/common/Landscape";
import { DeleteChatDialog } from "./components/common/DeleteChatDialog";
import type { Session } from "./types";
import { SLASH_COMMANDS, type SlashCommandName } from "./lib/commands";
import { ContextDialog } from "./components/common/ContextDialog";
import { SettingsScreen } from "./components/settings/SettingsScreen";
import { ToolApprovalCard } from "./components/chat/ToolApprovalCard";
import { WorkspaceAgents } from "./components/workspace/WorkspaceAgents";
import { WorkspaceFiles } from "./components/workspace/WorkspaceFiles";
import {
  WorkspaceInspectorPopover,
  prefetchWorkspaceInspector,
} from "./components/workspace/WorkspaceInspectorPopover";
import { WorkspaceSidePane } from "./components/workspace/WorkspaceSidePane";
import { WorkspaceTerminal } from "./components/workspace/WorkspaceTerminal";
import { WorkspaceList } from "./components/workspace/WorkspaceList";
import { WorkspaceSwitcher } from "./components/workspace/WorkspaceSwitcher";
import { readCollapsedWorkspaces, saveCollapsedWorkspaces } from "./lib/workspaceCollapse";
import { Composer } from "./components/chat/Composer";
import { Conversation } from "./components/chat/Conversation";
import { useHarness } from "./hooks/useHarness";
import { useTheme } from "./hooks/useTheme";
import { readPreferences, repoName, type ModelCatalog, type Preferences, type ProviderId } from "./config";
import { useModelCatalog } from "./hooks/useModelCatalog";
import { isTauri, pickWorkspaceDirectory } from "./desktop";
import { getWorkspaceSkillsTrust, patchWorkspaceSettings, type KeyProvider } from "./api/client";
import type { WorkspaceTrustSkill } from "./api/types";
import { WorkspaceSkillsTrustDialog } from "./components/settings/WorkspaceSkillsTrustDialog";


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

function isProviderId(value: string | null | undefined): value is ProviderId {
  return value === "deepseek" || value === "openrouter" || value === "groq" || value === "ollama";
}

export function resolveInheritedModel({
  targetWorkspace,
  activeSession,
  sessions,
  preferences,
  catalog,
}: {
  targetWorkspace?: string;
  activeSession?: Session;
  sessions: Session[];
  preferences: Preferences;
  catalog: ModelCatalog;
}): { provider: ProviderId; model: string } {
  if (
    activeSession?.model &&
    isProviderId(activeSession.provider) &&
    (!targetWorkspace || activeSession.workspace === targetWorkspace)
  ) {
    return { provider: activeSession.provider, model: activeSession.model };
  }
  if (targetWorkspace) {
    const recentInWorkspace = sessions.find(
      (item) => item.workspace === targetWorkspace && Boolean(item.model) && isProviderId(item.provider),
    );
    if (recentInWorkspace?.model && isProviderId(recentInWorkspace.provider)) {
      return { provider: recentInWorkspace.provider, model: recentInWorkspace.model };
    }
  }
  if (activeSession?.model && isProviderId(activeSession.provider)) {
    return { provider: activeSession.provider, model: activeSession.model };
  }
  const recentAny = sessions.find((item) => Boolean(item.model) && isProviderId(item.provider));
  if (recentAny?.model && isProviderId(recentAny.provider)) {
    return { provider: recentAny.provider, model: recentAny.model };
  }
  const allModels = catalog.providers.flatMap((provider) => provider.models);
  const preferredInCatalog = allModels.find(
    (item) => item.provider === preferences.provider && item.modelId === preferences.model,
  );
  if (!preferredInCatalog?.available) {
    const firstAvailable = allModels.find((item) => item.available);
    if (firstAvailable) {
      return { provider: firstAvailable.provider, model: firstAvailable.modelId };
    }
  }
  return { provider: preferences.provider, model: preferences.model };
}

function WorkspaceDialog({
  preferences,
  initialError = "",
  onSave,
  onClose,
}: {
  preferences: Preferences;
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
      aria-label="Set up a workspace"
      ref={dialog}
      onCancel={(event) => { event.preventDefault(); if (!locked) onClose(); }}
      onClick={(e) => {
        if (e.target === dialog.current && !locked) onClose();
      }}
    >
      <div className="dialog-heading">
        <div>
          <h2>Set up a workspace</h2>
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
          void onSave({ ...values, repo: values.repo.trim() })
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
              ? "Choose a folder on this Mac, or paste a path. The Vire server must be running locally."
              : "A local directory accessible to the Vire server."}
          </small>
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
  const [rightPane, setRightPane] = useState<"home" | "files" | "terminal" | null>(null);
  const [filesInitialMode, setFilesInitialMode] = useState<"files" | "changes">("files");
  const [inspectorOpen, setInspectorOpen] = useState(false);
  const [agentsOpen, setAgentsOpen] = useState(false);
  const rightPaneToggle = useRef<HTMLButtonElement>(null);
  const inspectorToggle = useRef<HTMLButtonElement>(null);
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [settingsSession, setSettingsSession] = useState<{ session: Session; section: WorkspaceSettingsSection } | null>(null);
  const [workspaceSettingsPath, setWorkspaceSettingsPath] = useState<string | null>(null);
  const [workspaceDialog, setWorkspaceDialog] = useState<{
    path?: string;
    error?: string;
  } | null>(null);
  const [creatingChat, setCreatingChat] = useState(false);
  const [collapsedWorkspaces, setCollapsedWorkspaces] = useState<Set<string>>(readCollapsedWorkspaces);
  const [selectedWorkspace, setSelectedWorkspace] = useState<string | null>(() => {
    try {
      const saved = localStorage.getItem("harness.selectedWorkspace");
      return !saved || saved === "__all__" ? null : saved;
    } catch {
      return null;
    }
  });
  const [deleteTarget, setDeleteTarget] = useState<Session | null>(null);
  const [deleteWorkspaceTarget, setDeleteWorkspaceTarget] = useState<string | null>(null);
  const [trustPrompt, setTrustPrompt] = useState<{
    workspaceId: string;
    workspacePath: string;
    skills: WorkspaceTrustSkill[];
  } | null>(null);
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
  const activeWorkspacePath = session?.workspace || "";
  const activeWorkspaceId = activeWorkspacePath ? harness.workspaceIds.get(activeWorkspacePath) : undefined;
  const currentModel = session?.model || preferences.model;
  const chatSessions = sessions.filter((item) => item.workspace || item.messages.length);

  useEffect(() => {
    setInspectorOpen(false);
    if (activeWorkspaceId) {
      prefetchWorkspaceInspector(activeWorkspaceId);
    }
  }, [activeWorkspaceId]);

  useEffect(() => {
    if (!activeWorkspaceId || !activeWorkspacePath) {
      setTrustPrompt(null);
      return;
    }
    const controller = new AbortController();
    void getWorkspaceSkillsTrust(activeWorkspaceId, controller.signal)
      .then((res) => {
        if (controller.signal.aborted) return;
        if (res.trust_workspace_skills === null && res.workspace_skills.length > 0) {
          setTrustPrompt({
            workspaceId: activeWorkspaceId,
            workspacePath: activeWorkspacePath,
            skills: res.workspace_skills,
          });
        } else {
          setTrustPrompt(null);
        }
      })
      .catch(() => {
        if (!controller.signal.aborted) setTrustPrompt(null);
      });
    return () => controller.abort();
  }, [activeWorkspaceId, activeWorkspacePath]);

  useEffect(() => {
    saveCollapsedWorkspaces(collapsedWorkspaces);
  }, [collapsedWorkspaces]);

  useEffect(() => {
    try {
      localStorage.setItem("harness.selectedWorkspace", selectedWorkspace ?? "__all__");
    } catch {
      /* optional */
    }
  }, [selectedWorkspace]);

  useEffect(() => {
    if (!selectedWorkspace || booting) return;
    if (
      !harness.workspacePaths.includes(selectedWorkspace) &&
      !sessions.some((item) => item.workspace === selectedWorkspace)
    ) {
      setSelectedWorkspace(null);
    }
  }, [selectedWorkspace, booting, harness.workspacePaths, sessions]);

  const expandWorkspace = useCallback((workspace?: string) => {
    if (!workspace) return;
    setCollapsedWorkspaces((current) => {
      if (!current.has(workspace)) return current;
      const next = new Set(current);
      next.delete(workspace);
      return next;
    });
  }, []);

  const handleSelectWorkspace = useCallback((workspace: string | null) => {
    setSelectedWorkspace(workspace);
    if (!workspace) return;
    expandWorkspace(workspace);
    if (session?.workspace !== workspace) {
      let latest: Session | undefined;
      for (const item of chatSessions) {
        if (item.workspace !== workspace) continue;
        if (!latest || item.updated_at > latest.updated_at) latest = item;
      }
      if (latest) harness.selectSession(latest.id);
    }
  }, [expandWorkspace, session?.workspace, chatSessions, harness]);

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
  const createWorkspace = useCallback(async (values: Preferences) => {
    const path = await newSession({
      workspace_path: values.repo,
      provider: values.provider,
      model: values.model,
    });
    const updated = { ...values, repo: path };
    expandWorkspace(path);
    setSelectedWorkspace(path);
    setDrafts((current) => ({ ...current, new: "" }));
    setPreferences(updated);
    try {
      localStorage.setItem("harness.preferences", JSON.stringify(updated));
    } catch {
      /* optional */
    }
    setWorkspaceDialog(null);
  }, [newSession, expandWorkspace]);

  const chooseWorkspace = useCallback(async () => {
    if (booting || pickingWorkspace) return;
    const inherited = resolveInheritedModel({
      activeSession: session,
      sessions,
      preferences,
      catalog: modelCatalog,
    });
    if (!isTauri()) {
      setWorkspaceDialog({});
      return;
    }
    setPickingWorkspace(true);
    let folder: string | null = null;
    try {
      folder = await pickWorkspaceDirectory();
      if (!folder) return;
      await createWorkspace({ ...preferences, ...inherited, repo: folder });
    } catch (cause) {
      setWorkspaceDialog({
        path: folder ?? undefined,
        error: cause instanceof Error ? cause.message : String(cause),
      });
    } finally {
      setPickingWorkspace(false);
    }
  }, [booting, pickingWorkspace, session, sessions, preferences, modelCatalog, createWorkspace]);

  const openNewChat = useCallback((workspace?: string) => {
    if (booting || pickingWorkspace || creatingChat) return;
    const target = workspace ?? selectedWorkspace ?? currentRepo;
    setNavOpen(false);
    if (!target) {
      void chooseWorkspace();
      return;
    }
    expandWorkspace(target);
    const inherited = resolveInheritedModel({
      targetWorkspace: target,
      activeSession: session,
      sessions,
      preferences,
      catalog: modelCatalog,
    });
    setCreatingChat(true);
    void createWorkspace({ ...preferences, ...inherited, repo: target })
      .then(() => {
        window.requestAnimationFrame(() => input.current?.focus());
      })
      .catch(() => {
        /* Error state is surfaced via useHarness banner */
      })
      .finally(() => setCreatingChat(false));
  }, [booting, pickingWorkspace, creatingChat, selectedWorkspace, currentRepo, chooseWorkspace, expandWorkspace, session, sessions, preferences, modelCatalog, createWorkspace]);
  const startNew = () => openNewChat();
  useEffect(() => {
    const handle = (e: KeyboardEvent) => {
      if (settingsSession || workspaceSettingsPath || settingsOpen || workspaceDialog || trustPrompt || pickingWorkspace || deleteTarget || deleteWorkspaceTarget || modelDialogOpen || contextSessionId) return;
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
        if (!navOpen && !searchOpen) setRightPane(null);
        setSearchOpen(false);
      }
    };
    window.addEventListener("keydown", handle);
    return () => window.removeEventListener("keydown", handle);
  }, [openNewChat, settingsSession, workspaceSettingsPath, settingsOpen, workspaceDialog, trustPrompt, pickingWorkspace, deleteTarget, deleteWorkspaceTarget, modelDialogOpen, contextSessionId, navOpen, searchOpen]);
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
              Vire
            </span>
          </div>
          <div className="sidebar-brand-actions">
            <button
              className="icon-button"
              aria-label="New chat"
              title="New chat (⇧⌘O)"
              onClick={() => void startNew()}
              disabled={booting || pickingWorkspace || creatingChat}
            >
              <Plus size={16} />
            </button>
            <button
              className={`icon-button${searchOpen ? " is-active" : ""}`}
              aria-label="Search chats"
              aria-expanded={searchOpen}
              title="Search chats (⌘K)"
              onClick={() => setSearchOpen(!searchOpen)}
            >
              <Search size={15} />
            </button>
            <button
              className="icon-button sidebar-collapse"
              aria-label="Hide sidebar"
              title="Hide sidebar"
              onClick={() => {
                setSidebarHidden(true);
                setNavOpen(false);
              }}
            >
              <PanelLeft size={17} />
            </button>
          </div>
        </div>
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
        <WorkspaceSwitcher
          workspacePaths={harness.workspacePaths}
          sessions={chatSessions}
          runs={runs}
          selectedWorkspace={selectedWorkspace}
          onSelectWorkspace={handleSelectWorkspace}
          onAddWorkspace={() => void chooseWorkspace()}
          disabled={pickingWorkspace}
        />
        <div className="sidebar-section-heading">
          <span>{selectedWorkspace ? "Sessions" : "Workspaces"}</span>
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
            selectedWorkspace={selectedWorkspace}
            deleteDisabled={pickingWorkspace}
            onSelect={(id) => {
              const picked = sessions.find((item) => item.id === id);
              expandWorkspace(picked?.workspace);
              harness.selectSession(id);
              setNavOpen(false);
            }}
            onDelete={setDeleteTarget}
            onDeleteWorkspace={setDeleteWorkspaceTarget}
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
            {session?.workspace && activeWorkspaceId && (
              <button
                ref={inspectorToggle}
                type="button"
                className={`workspace-panel-toggle${inspectorOpen ? " is-active" : ""}`}
                aria-expanded={inspectorOpen}
                aria-haspopup="dialog"
                aria-label="Workspace inspector"
                title="Workspace inspector"
                onClick={() => setInspectorOpen((current) => !current)}
              >
                <FolderGit2 size={16} />
              </button>
            )}
            {session?.workspace && (
              <button
                ref={rightPaneToggle}
                type="button"
                className={`workspace-panel-toggle${rightPane !== null ? " is-active" : ""}`}
                aria-expanded={rightPane !== null}
                aria-label="Toggle right side pane"
                title="Toggle right side pane"
                onClick={() => setRightPane((current) => (current ? null : "home"))}
              >
                <PanelRight size={16} />
              </button>
            )}
            {inspectorOpen && session?.workspace && activeWorkspaceId && (
              <WorkspaceInspectorPopover
                key={activeWorkspaceId}
                workspaceId={activeWorkspaceId}
                anchorRef={inspectorToggle}
                onClose={() => setInspectorOpen(false)}
                onOpenChanges={() => {
                  setFilesInitialMode("changes");
                  setRightPane("files");
                  setInspectorOpen(false);
                }}
              />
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
                onModelSelect={async (model, provider) => {
                  if (!session) return false;
                  const ok = await changeSessionModel(session.id, model, provider as KeyProvider);
                  if (ok && isProviderId(provider)) {
                    const updated = { ...preferences, model, provider };
                    setPreferences(updated);
                    try { localStorage.setItem("harness.preferences", JSON.stringify(updated)); } catch { /* optional */ }
                  }
                  return ok;
                }}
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
          {rightPane === "home" && session?.workspace && (
            <WorkspaceSidePane
              key={`side-pane-${session.id}`}
              onOpenFiles={() => {
                setFilesInitialMode("files");
                setRightPane("files");
              }}
              onOpenTerminal={() => setRightPane("terminal")}
              onOpenAgents={() => setAgentsOpen(true)}
              onOpenSettings={(section) => setSettingsSession({ session, section })}
              onClose={() => {
                setRightPane(null);
                rightPaneToggle.current?.focus();
              }}
            />
          )}
          {rightPane === "files" && session?.workspace && (
            <WorkspaceFiles
              key={session.id}
              sessionId={session.id}
              initialMode={filesInitialMode}
              onBack={() => setRightPane("home")}
              onClose={() => {
                setRightPane(null);
                rightPaneToggle.current?.focus();
              }}
            />
          )}
          {rightPane === "terminal" && session?.workspace && (
            <WorkspaceTerminal
              key={session.id}
              sessionId={session.id}
              onBack={() => setRightPane("home")}
              onClose={() => {
                setRightPane(null);
                rightPaneToggle.current?.focus();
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
      {settingsSession?.session.workspace && (
        <WorkspaceSettingsDialog key={`${settingsSession.session.id}-${settingsSession.section}`}
          workspacePath={settingsSession.session.workspace}
          workspaceId={harness.workspaceIds.get(settingsSession.session.workspace)}
          sessionId={settingsSession.session.id} sessionTitle={settingsSession.session.title}
          section={settingsSession.section}
          running={Boolean(runs[settingsSession.session.id])}
          onRegister={harness.rememberWorkspace} onClose={() => setSettingsSession(null)} />
      )}
      {workspaceSettingsPath && (
        <WorkspaceSettingsDialog workspacePath={workspaceSettingsPath}
          workspaceId={harness.workspaceIds.get(workspaceSettingsPath)}
          onRegister={harness.rememberWorkspace} onClose={() => setWorkspaceSettingsPath(null)} />
      )}
      {workspaceDialog && (
        <WorkspaceDialog
          preferences={{
            ...preferences,
            ...resolveInheritedModel({
              targetWorkspace: workspaceDialog.path ?? currentRepo,
              activeSession: session,
              sessions,
              preferences,
              catalog: modelCatalog,
            }),
            repo: workspaceDialog.path ?? currentRepo,
          }}
          initialError={workspaceDialog.error}
          onSave={createWorkspace}
          onClose={() => setWorkspaceDialog(null)}
        />
      )}
      {trustPrompt && (
        <WorkspaceSkillsTrustDialog
          key={trustPrompt.workspaceId}
          workspacePath={trustPrompt.workspacePath}
          skills={trustPrompt.skills}
          onDecision={async (trust) => {
            await patchWorkspaceSettings(trustPrompt.workspaceId, { trust_workspace_skills: trust });
            setTrustPrompt(null);
          }}
          onClose={() => setTrustPrompt(null)}
        />
      )}
    </div>
  );
}
