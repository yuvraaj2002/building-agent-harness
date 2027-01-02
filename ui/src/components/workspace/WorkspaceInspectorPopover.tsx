import { useEffect, useMemo, useRef, useState, type FormEvent, type RefObject } from "react";
import {
  Check,
  ChevronDown,
  FileDiff,
  Folder,
  GitBranch,
  Laptop,
  UploadCloud,
} from "lucide-react";
import {
  checkoutWorkspaceBranch,
  commitAndPushWorkspace,
  getWorkspaceInspector,
  openWorkspaceTarget,
} from "../../api/client";
import type {
  CommitPushResponse,
  EditorOption,
  EditorTarget,
  WorkspaceGitStatus,
  WorkspaceInspectorResponse,
} from "../../api/types";
import { EditorIcon } from "./EditorIcon";
import "./WorkspaceInspectorPopover.css";

const PREFERRED_EDITOR_KEY = "harness.preferredEditor";

const inspectorCache = new Map<string, WorkspaceInspectorResponse>();
const inflightPrefetches = new Map<string, Promise<WorkspaceInspectorResponse>>();

export function prefetchWorkspaceInspector(workspaceId: string): void {
  if (!workspaceId || inflightPrefetches.has(workspaceId)) return;
  const request = getWorkspaceInspector(workspaceId);
  inflightPrefetches.set(workspaceId, request);
  void request
    .then(
      (response) => {
        if (inflightPrefetches.get(workspaceId) === request) {
          inspectorCache.set(workspaceId, response);
        }
      },
      () => {
        /* Prefetch failures are swallowed so opening can retry cleanly. */
      },
    )
    .finally(() => {
      if (inflightPrefetches.get(workspaceId) === request) {
        inflightPrefetches.delete(workspaceId);
      }
    });
}

export function clearWorkspaceInspectorCache(): void {
  inspectorCache.clear();
  inflightPrefetches.clear();
}

interface WorkspaceInspectorPopoverProps {
  workspaceId: string;
  anchorRef: RefObject<HTMLElement | null>;
  onClose: () => void;
  onOpenChanges: () => void;
}

interface Notice {
  tone: "success" | "error";
  text: string;
}

function readPreferredEditor(): EditorOption["id"] | null {
  try {
    const value = localStorage.getItem(PREFERRED_EDITOR_KEY);
    if (value === "vscode" || value === "cursor" || value === "zed" || value === "windsurf") {
      return value;
    }
    return null;
  } catch {
    return null;
  }
}

function savePreferredEditor(editorId: EditorOption["id"]): void {
  try {
    localStorage.setItem(PREFERRED_EDITOR_KEY, editorId);
  } catch {
    /* localStorage may be unavailable */
  }
}

function formatBranchLabel(git: WorkspaceGitStatus): string {
  if (git.detached) {
    return git.branch ? `DETACHED (${git.branch.slice(0, 7)})` : "DETACHED";
  }
  return git.branch ?? "HEAD";
}

function formatCommitPushFeedback(res: CommitPushResponse, fallbackBranch: string | null): Notice | null {
  const shortSha = res.commit_sha ? res.commit_sha.slice(0, 7) : "";
  const branch = res.branch ?? res.git.branch ?? fallbackBranch ?? "branch";
  const commitLabel = shortSha ? `Committed ${shortSha}` : "Committed";

  if (res.committed && res.pushed) {
    return { tone: "success", text: `${commitLabel} and pushed to ${branch}` };
  }
  if (res.committed && !res.pushed && !res.error) {
    return { tone: "success", text: commitLabel };
  }
  if (!res.committed && res.pushed) {
    return { tone: "success", text: `Pushed to ${branch}` };
  }
  if (res.committed && !res.pushed && res.error) {
    return { tone: "error", text: `${commitLabel}, push failed: ${res.error}` };
  }
  if (res.error) {
    return { tone: "error", text: res.error };
  }
  return null;
}

export function WorkspaceInspectorPopover({
  workspaceId,
  anchorRef,
  onClose,
  onOpenChanges,
}: WorkspaceInspectorPopoverProps) {
  const popoverRef = useRef<HTMLDivElement>(null);
  const mutationVersionRef = useRef(0);
  const [data, setData] = useState<WorkspaceInspectorResponse | null>(
    () => inspectorCache.get(workspaceId) ?? null,
  );
  const [loading, setLoading] = useState<boolean>(
    () => !inspectorCache.has(workspaceId),
  );
  const [loadError, setLoadError] = useState<string | null>(null);
  const [reloadToken, setReloadToken] = useState(0);

  const [preferredEditorId, setPreferredEditorId] = useState<EditorOption["id"] | null>(readPreferredEditor);
  const [editorMenuOpen, setEditorMenuOpen] = useState(false);
  const [openingTarget, setOpeningTarget] = useState<EditorTarget | null>(null);
  const [openError, setOpenError] = useState<string | null>(null);

  const [branchMenuOpen, setBranchMenuOpen] = useState(false);
  const [branchFilter, setBranchFilter] = useState("");
  const [checkingOutBranch, setCheckingOutBranch] = useState<string | null>(null);
  const [branchError, setBranchError] = useState<string | null>(null);

  const [commitOpen, setCommitOpen] = useState(false);
  const [commitMessage, setCommitMessage] = useState("");
  const [pushAfterCommit, setPushAfterCommit] = useState(true);
  const [committing, setCommitting] = useState(false);
  const [commitFeedback, setCommitFeedback] = useState<Notice | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    const cached = inspectorCache.get(workspaceId) ?? null;
    const startMutationVersion = mutationVersionRef.current;

    if (cached) {
      setData(cached);
      setLoading(false);
      setLoadError(null);
    } else {
      setData(null);
      setLoading(true);
      setLoadError(null);
    }

    void getWorkspaceInspector(workspaceId, controller.signal).then(
      (response) => {
        if (controller.signal.aborted) return;
        if (mutationVersionRef.current !== startMutationVersion) return;
        inspectorCache.set(workspaceId, response);
        setData(response);
        setLoadError(null);
        setLoading(false);
      },
      (err: unknown) => {
        if (controller.signal.aborted) return;
        if (cached || inspectorCache.has(workspaceId)) {
          setLoading(false);
          return;
        }
        setLoadError(err instanceof Error ? err.message : String(err));
        setLoading(false);
      },
    );
    return () => controller.abort();
  }, [workspaceId, reloadToken]);

  useEffect(() => {
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key !== "Escape") return;
      event.preventDefault();
      event.stopPropagation();
      onClose();
      anchorRef.current?.focus();
    };
    const handleMouseDown = (event: MouseEvent) => {
      const target = event.target as Node | null;
      if (!target) return;
      if (popoverRef.current?.contains(target)) return;
      if (anchorRef.current?.contains(target)) return;
      onClose();
    };
    window.addEventListener("keydown", handleKeyDown, true);
    document.addEventListener("mousedown", handleMouseDown);
    return () => {
      window.removeEventListener("keydown", handleKeyDown, true);
      document.removeEventListener("mousedown", handleMouseDown);
    };
  }, [anchorRef, onClose]);

  const selectedEditor = useMemo(() => {
    if (!data?.editors.length) return null;
    return data.editors.find((editor) => editor.id === preferredEditorId) ?? data.editors[0];
  }, [data?.editors, preferredEditorId]);

  const filteredBranches = useMemo(() => {
    if (!data?.git.branches) return [];
    const needle = branchFilter.trim().toLowerCase();
    if (!needle) return data.git.branches;
    return data.git.branches.filter((branch) => branch.toLowerCase().includes(needle));
  }, [data?.git.branches, branchFilter]);

  async function handleOpen(target: EditorTarget) {
    setOpenError(null);
    setOpeningTarget(target);
    try {
      const res = await openWorkspaceTarget(workspaceId, target);
      if (!res.opened) {
        setOpenError(`Could not open ${target}.`);
      }
    } catch (err: unknown) {
      setOpenError(err instanceof Error ? err.message : String(err));
    } finally {
      setOpeningTarget(null);
    }
  }

  function handleSelectEditor(editor: EditorOption) {
    setPreferredEditorId(editor.id);
    savePreferredEditor(editor.id);
    setEditorMenuOpen(false);
    void handleOpen(editor.id);
  }

  async function handleCheckout(branch: string) {
    if (!data?.git) return;
    if (!data.git.detached && branch === data.git.branch) {
      setBranchMenuOpen(false);
      return;
    }
    setBranchError(null);
    setCheckingOutBranch(branch);
    try {
      const res = await checkoutWorkspaceBranch(workspaceId, branch);
      mutationVersionRef.current += 1;
      const base = inspectorCache.get(workspaceId) ?? data;
      const updated = { ...base, git: res.git };
      inspectorCache.set(workspaceId, updated);
      setData(updated);
      setBranchFilter("");
      setBranchMenuOpen(false);
      setCommitFeedback(null);
    } catch (err: unknown) {
      setBranchError(err instanceof Error ? err.message : String(err));
    } finally {
      setCheckingOutBranch(null);
    }
  }

  async function handleCommitSubmit(event: FormEvent) {
    event.preventDefault();
    if (!data?.git) return;
    const trimmed = commitMessage.trim();
    const canPushOnly = data.git.ahead > 0 && !data.git.has_uncommitted_changes && pushAfterCommit;
    if (committing || (!trimmed && !canPushOnly)) return;

    setCommitFeedback(null);
    setCommitting(true);
    try {
      const res = await commitAndPushWorkspace(workspaceId, {
        message: trimmed,
        stage_all: true,
        push: pushAfterCommit,
      });
      mutationVersionRef.current += 1;
      const base = inspectorCache.get(workspaceId) ?? data;
      const updated = { ...base, git: res.git };
      inspectorCache.set(workspaceId, updated);
      setData(updated);
      if (res.committed) {
        setCommitMessage("");
      }
      setCommitFeedback(formatCommitPushFeedback(res, data.git.branch));
    } catch (err: unknown) {
      setCommitFeedback({
        tone: "error",
        text: err instanceof Error ? err.message : String(err),
      });
    } finally {
      setCommitting(false);
    }
  }

  const git = data?.git;
  const trimmedCommitMessage = commitMessage.trim();
  const canPushOnly = Boolean(git && git.ahead > 0 && !git.has_uncommitted_changes && pushAfterCommit);
  const submitDisabled = committing || (!trimmedCommitMessage && !canPushOnly);
  const submitLabel = committing
    ? "Working…"
    : !trimmedCommitMessage && canPushOnly
      ? "Push"
      : pushAfterCommit
        ? "Commit & push"
        : "Commit";

  return (
    <div
      ref={popoverRef}
      className="workspace-inspector-popover"
      role="dialog"
      aria-label="Workspace inspector"
    >
      {loading ? (
        <div className="workspace-inspector-skeleton" role="status">
          <span className="workspace-inspector-sr-only">Loading workspace…</span>
          <div className="workspace-inspector-section" aria-hidden="true">
            <div className="workspace-inspector-skeleton-row">
              <span className="workspace-inspector-skeleton-icon" />
              <span className="workspace-inspector-skeleton-bar" style={{ width: "58%" }} />
            </div>
            <div className="workspace-inspector-skeleton-row">
              <span className="workspace-inspector-skeleton-icon" />
              <span className="workspace-inspector-skeleton-bar" style={{ width: "46%" }} />
            </div>
          </div>
          <div className="workspace-inspector-divider" aria-hidden="true" />
          <div className="workspace-inspector-section" aria-hidden="true">
            <div className="workspace-inspector-skeleton-row">
              <span className="workspace-inspector-skeleton-icon" />
              <span className="workspace-inspector-skeleton-bar" style={{ width: "36%" }} />
            </div>
            <div className="workspace-inspector-skeleton-row">
              <span className="workspace-inspector-skeleton-icon" />
              <span className="workspace-inspector-skeleton-bar" style={{ width: "52%" }} />
            </div>
            <div className="workspace-inspector-skeleton-row">
              <span className="workspace-inspector-skeleton-icon" />
              <span className="workspace-inspector-skeleton-bar" style={{ width: "68%" }} />
            </div>
          </div>
        </div>
      ) : loadError || !data ? (
        <div className="workspace-inspector-section">
          <div className="workspace-inspector-status workspace-inspector-status-error">
            <p role="alert">{loadError ?? "Could not load workspace details."}</p>
            <button
              type="button"
              className="secondary-button"
              onClick={() => setReloadToken((value) => value + 1)}
            >
              Retry
            </button>
          </div>
        </div>
      ) : (
        <>
          <div className="workspace-inspector-section">
            <div className="workspace-inspector-row workspace-inspector-row-static workspace-inspector-row-machine">
              <span className="workspace-inspector-icon-slot">
                <Laptop size={14} aria-hidden="true" />
              </span>
              <span className="workspace-inspector-row-main" title={data.workspace_path}>
                {data.machine_name}
              </span>
              <button
                type="button"
                className="workspace-inspector-icon-btn"
                aria-label="Open workspace folder"
                title="Open workspace folder"
                disabled={openingTarget !== null}
                onClick={() => void handleOpen("finder")}
              >
                <Folder size={14} aria-hidden="true" />
              </button>
            </div>

            {selectedEditor ? (
              <>
                <div className="workspace-inspector-split">
                  <button
                    type="button"
                    className="workspace-inspector-split-main"
                    disabled={openingTarget !== null}
                    onClick={() => void handleOpen(selectedEditor.id)}
                  >
                    <span className="workspace-inspector-icon-slot">
                      <EditorIcon id={selectedEditor.id} size={16} />
                    </span>
                    <span>Open in {selectedEditor.label}</span>
                  </button>
                  <button
                    type="button"
                    className="workspace-inspector-split-toggle"
                    aria-label="Choose editor"
                    aria-expanded={editorMenuOpen}
                    onClick={() => {
                      setEditorMenuOpen((open) => !open);
                      setBranchMenuOpen(false);
                      setCommitOpen(false);
                    }}
                  >
                    <ChevronDown
                      size={14}
                      aria-hidden="true"
                      className="workspace-inspector-chevron"
                      data-open={editorMenuOpen}
                    />
                  </button>
                </div>

                {editorMenuOpen && (
                  <div className="workspace-inspector-subpanel" role="menu" aria-label="Detected editors">
                    <div className="workspace-inspector-menu-list">
                      {data.editors.map((editor) => {
                        const active = editor.id === selectedEditor.id;
                        return (
                          <button
                            key={editor.id}
                            type="button"
                            role="menuitem"
                            className="workspace-inspector-menu-item"
                            aria-current={active ? "true" : undefined}
                            disabled={openingTarget !== null}
                            onClick={() => handleSelectEditor(editor)}
                          >
                            <span className="workspace-inspector-menu-item-label">
                              <EditorIcon id={editor.id} size={15} />
                              <span>{editor.label}</span>
                            </span>
                            {active && <Check size={13} aria-hidden="true" />}
                          </button>
                        );
                      })}
                    </div>
                  </div>
                )}
              </>
            ) : (
              <div className="workspace-inspector-muted-row">No editor detected</div>
            )}

            {openError && (
              <p className="workspace-inspector-notice workspace-inspector-notice-error" role="alert">
                {openError}
              </p>
            )}
          </div>

          <div className="workspace-inspector-divider" role="separator" />

          <div className="workspace-inspector-section">
            {!data.git.is_git_repo ? (
              <div className="workspace-inspector-muted-row">Not a Git repository</div>
            ) : (
              <>
                <button
                  type="button"
                  className="workspace-inspector-row"
                  aria-expanded={branchMenuOpen}
                  onClick={() => {
                    setBranchMenuOpen((open) => !open);
                    setEditorMenuOpen(false);
                    setCommitOpen(false);
                    setBranchError(null);
                  }}
                >
                  <span className="workspace-inspector-icon-slot">
                    <GitBranch size={14} aria-hidden="true" />
                  </span>
                  <span className="workspace-inspector-row-main workspace-inspector-branch-label">
                    {formatBranchLabel(data.git)}
                  </span>
                  {(data.git.ahead > 0 || data.git.behind > 0) && (
                    <span className="workspace-inspector-ahead-behind">
                      {data.git.ahead > 0 && <span>↑{data.git.ahead}</span>}
                      {data.git.behind > 0 && <span>↓{data.git.behind}</span>}
                    </span>
                  )}
                  <ChevronDown
                    size={14}
                    aria-hidden="true"
                    className="workspace-inspector-chevron"
                    data-open={branchMenuOpen}
                  />
                </button>

                {branchMenuOpen && (
                  <div className="workspace-inspector-subpanel">
                    {data.git.branches.length > 8 && (
                      <input
                        type="search"
                        className="workspace-inspector-search"
                        placeholder="Filter branches…"
                        aria-label="Filter branches"
                        value={branchFilter}
                        onChange={(event) => setBranchFilter(event.target.value)}
                      />
                    )}
                    <div className="workspace-inspector-menu-list" role="menu" aria-label="Local branches">
                      {filteredBranches.length > 0 ? (
                        filteredBranches.map((branch) => {
                          const active = !data.git.detached && branch === data.git.branch;
                          return (
                            <button
                              key={branch}
                              type="button"
                              role="menuitem"
                              className="workspace-inspector-menu-item"
                              aria-current={active ? "true" : undefined}
                              disabled={checkingOutBranch !== null}
                              onClick={() => void handleCheckout(branch)}
                            >
                              <span title={branch}>{branch}</span>
                              {active && <Check size={13} aria-hidden="true" />}
                            </button>
                          );
                        })
                      ) : (
                        <div className="workspace-inspector-muted-row">No matching branches</div>
                      )}
                    </div>
                    {branchError && (
                      <p className="workspace-inspector-notice workspace-inspector-notice-error" role="alert">
                        {branchError}
                      </p>
                    )}
                  </div>
                )}

                <button
                  type="button"
                  className="workspace-inspector-row"
                  aria-expanded={commitOpen}
                  onClick={() => {
                    setCommitOpen((open) => !open);
                    setEditorMenuOpen(false);
                    setBranchMenuOpen(false);
                  }}
                >
                  <span className="workspace-inspector-icon-slot">
                    <UploadCloud size={14} aria-hidden="true" />
                  </span>
                  <span className="workspace-inspector-row-main">Commit &amp; push</span>
                  <ChevronDown
                    size={14}
                    aria-hidden="true"
                    className="workspace-inspector-chevron"
                    data-open={commitOpen}
                  />
                </button>

                {commitOpen && (
                  <div className="workspace-inspector-subpanel">
                    <form
                      className="workspace-inspector-commit-form"
                      onSubmit={(event) => void handleCommitSubmit(event)}
                    >
                      <input
                        type="text"
                        className="workspace-inspector-commit-input"
                        placeholder="Commit message"
                        aria-label="Commit message"
                        value={commitMessage}
                        disabled={committing}
                        onChange={(event) => setCommitMessage(event.target.value)}
                      />
                      <div className="workspace-inspector-commit-footer">
                        <label className="workspace-inspector-checkbox">
                          <input
                            type="checkbox"
                            checked={pushAfterCommit}
                            disabled={committing}
                            onChange={(event) => setPushAfterCommit(event.target.checked)}
                          />
                          <span>Push</span>
                        </label>
                        <button
                          type="submit"
                          className="workspace-inspector-submit"
                          disabled={submitDisabled}
                        >
                          {submitLabel}
                        </button>
                      </div>
                    </form>
                    {commitFeedback && (
                      <p
                        className={`workspace-inspector-notice workspace-inspector-notice-${commitFeedback.tone}`}
                        role={commitFeedback.tone === "error" ? "alert" : "status"}
                      >
                        {commitFeedback.text}
                      </p>
                    )}
                  </div>
                )}

                <button
                  type="button"
                  className="workspace-inspector-row"
                  onClick={onOpenChanges}
                >
                  <span className="workspace-inspector-icon-slot">
                    <FileDiff size={14} aria-hidden="true" />
                  </span>
                  <span>Changes</span>
                  <span className="workspace-inspector-subtle">
                    {data.git.upstream ? `vs ${data.git.upstream}` : "vs HEAD"}
                  </span>
                  {data.git.changed_files === 0 ? (
                    <span className="workspace-inspector-clean">Clean</span>
                  ) : (
                    <span className="workspace-inspector-stats">
                      <span className="workspace-inspector-stat-add">
                        +{data.git.insertions.toLocaleString()}
                      </span>
                      <span className="workspace-inspector-stat-del">
                        -{data.git.deletions.toLocaleString()}
                      </span>
                    </span>
                  )}
                </button>
              </>
            )}
          </div>
        </>
      )}
    </div>
  );
}
