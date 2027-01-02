import {
  Component, lazy, Suspense, useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState,
  type MouseEvent as ReactMouseEvent, type ReactNode,
} from "react";
import {
  ArrowLeft, ChevronRight, Maximize2, Minimize2, RefreshCw, Search, X,
} from "lucide-react";
import { getWorkspaceChanges, inspectSessionFiles, searchWorkspacePaths, workspaceImageUrl } from "../../api/client";
import { isImagePath } from "../../lib/fileTypes";
import { sourceLines } from "./sourceHighlight";
import { WorkspacePathIcon } from "./WorkspacePathIcon";
import { WorkspaceDiffPreview } from "./WorkspaceDiffPreview";
import "./workspaceChanges.css";

const WorkspaceMarkdown = lazy(() => import("./WorkspaceMarkdown"));

interface Location {
  path: string;
  offset: number;
}

interface Props {
  sessionId: string;
  initialMode?: "files" | "changes";
  onClose: () => void;
  onBack?: () => void;
}

function fileName(path: string) {
  return path.split("/").filter(Boolean).at(-1) ?? path;
}

export function WorkspaceFiles({ sessionId, initialMode, onClose, onBack }: Props) {
  const [folders, setFolders] = useState<Location[]>([{ path: ".", offset: 0 }]);
  const [file, setFile] = useState<string>();
  const [browserMode, setBrowserMode] = useState<"files" | "changes">(initialMode ?? "files");
  const [change, setChange] = useState<string>();
  const [tabs, setTabs] = useState<string[]>([]);
  const [expanded, setExpanded] = useState(true);
  const [autoOpenFirstFile, setAutoOpenFirstFile] = useState(true);
  const [revision, setRevision] = useState(0);
  const [tabMenu, setTabMenu] = useState<{ path: string; index: number; x: number; y: number }>();
  const dialog = useRef<HTMLDialogElement>(null);
  const modeButton = useRef<HTMLButtonElement>(null);
  const searchInput = useRef<HTMLInputElement>(null);
  const tabMenuRef = useRef<HTMLDivElement>(null);
  const folder = folders[folders.length - 1];

  useEffect(() => {
    if (initialMode) {
      setBrowserMode(initialMode);
    }
  }, [initialMode]);

  useLayoutEffect(() => {
    const panel = dialog.current;
    if (!panel) return;
    panel.close();
    if (expanded) panel.showModal();
    else panel.show();
    modeButton.current?.focus();
  }, [expanded]);

  const openFile = useCallback((path: string) => {
    setAutoOpenFirstFile(false);
    setChange(undefined);
    setTabs((current) => current.includes(path) ? current : [...current, path]);
    setFile(path);
  }, []);

  function closeTab(path: string, index: number) {
    const remaining = tabs.filter((tab) => tab !== path);
    setTabs(remaining);
    if (file === path) setFile(remaining[index] ?? remaining[index - 1]);
  }

  function closeAllTabs() {
    setTabs([]);
    setFile(undefined);
    setTabMenu(undefined);
  }

  function closeTabsToRight(index: number) {
    if (index < 0 || index >= tabs.length - 1) {
      setTabMenu(undefined);
      return;
    }
    const anchor = tabs[index];
    const remaining = tabs.slice(0, index + 1);
    setTabs(remaining);
    if (file && !remaining.includes(file)) setFile(anchor);
    setTabMenu(undefined);
  }

  function openFileMenu(path: string, event: ReactMouseEvent) {
    if (!tabs.length) return;
    event.preventDefault();
    event.stopPropagation();
    setTabMenu({
      path,
      index: tabs.indexOf(path),
      x: Math.max(8, Math.min(event.clientX, window.innerWidth - 200)),
      y: Math.max(8, Math.min(event.clientY, window.innerHeight - 110)),
    });
  }

  useEffect(() => {
    if (!tabMenu) return;
    const close = () => setTabMenu(undefined);
    const onPointerDown = (event: PointerEvent) => {
      if (!tabMenuRef.current?.contains(event.target as Node)) close();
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
  }, [tabMenu]);

  function openEntry(entry: string) {
    if (entry.endsWith("/")) {
      setFolders((stack) => [...stack, { path: entry.slice(0, -1), offset: 0 }]);
    } else {
      openFile(entry);
    }
  }

  const preview = file && (
    <FilePreview key={JSON.stringify([sessionId, file, revision])}
      sessionId={sessionId} path={file} onOpen={openFile}
      onBack={expanded ? undefined : () => setFile(undefined)} />
  );

  return (
    <dialog
      ref={dialog}
      id="workspace-files-panel"
      className={`workspace-files${expanded ? " workspace-files-expanded" : ""}`}
      aria-labelledby="workspace-files-title"
      onCancel={(event) => {
        event.preventDefault();
        if (expanded) setExpanded(false);
      }}
      onKeyDown={(event) => {
        if (!expanded) return;
        event.stopPropagation();
        if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === "p") {
          event.preventDefault();
          searchInput.current?.focus();
          searchInput.current?.select();
        }
      }}
    >
      <div className="workspace-files-heading">
        {onBack && (
          <button
            type="button"
            className="icon-button"
            onClick={() => {
              dialog.current?.close();
              onBack();
            }}
            aria-label="Back to side pane"
            title="Back to side pane"
          >
            <ArrowLeft size={16} />
          </button>
        )}
        <h2 id="workspace-files-title">Workspace files</h2>
        <button className="icon-button" onClick={() => setRevision((value) => value + 1)} aria-label="Refresh files" title="Refresh files">
          <RefreshCw size={15} />
        </button>
        <button ref={modeButton} className="icon-button" onClick={() => {
          setAutoOpenFirstFile(!expanded && !file && !change);
          setExpanded(!expanded);
        }}
          aria-label={expanded ? "Restore side panel" : "Expand file viewer"}
          title={expanded ? "Restore side panel (Esc)" : "Expand file viewer"}>
          {expanded ? <Minimize2 size={16} /> : <Maximize2 size={16} />}
        </button>
        <button className="icon-button" onClick={() => {
          dialog.current?.close();
          onClose();
        }} aria-label="Close workspace files" title="Close workspace files">
          <X size={16} />
        </button>
      </div>
      <div className="workspace-files-body">
        <div className="workspace-file-browser" hidden={!expanded && Boolean(file || change) && (Boolean(change) || browserMode === "files")}>
          <div className="workspace-browser-modes" role="group" aria-label="Workspace browser">
            <button type="button" aria-pressed={browserMode === "files"} onClick={() => setBrowserMode("files")}>Files</button>
            <button type="button" aria-pressed={browserMode === "changes"} onClick={() => setBrowserMode("changes")}>Changes</button>
          </div>
          {browserMode === "changes" ? (
            <ChangesListing key={JSON.stringify([sessionId, revision])} sessionId={sessionId}
              selected={change} onOpen={(path) => { setAutoOpenFirstFile(false); setChange(path); }} />
          ) : <>
          {expanded && (
            <QuickOpen key={revision} sessionId={sessionId} input={searchInput} onOpen={openFile} />
          )}
          {folder.path !== "." && (
            <div className="workspace-files-toolbar">
              <button className="icon-button" onClick={() => setFolders((stack) => stack.slice(0, -1))}
                aria-label="Parent folder" title="Parent folder">
                <ArrowLeft size={15} />
              </button>
              <code title={folder.path}>{folder.path}</code>
            </div>
          )}
          <FolderListing key={JSON.stringify([sessionId, folder.path, folder.offset, revision])}
            sessionId={sessionId} {...folder} selected={file} onOpen={openEntry}
            onFileMenu={openFileMenu}
            onAutoOpen={expanded && autoOpenFirstFile && !file && !change ? openFile : undefined}
            onPage={(offset) => setFolders((stack) => [...stack.slice(0, -1), { ...folder, offset }])} />
          </>}
        </div>
        <div className="workspace-editor" hidden={!expanded && !file && !change || !expanded && browserMode === "changes" && !change}>
          {expanded && tabs.length > 0 && (
            <nav className="workspace-editor-tabs" aria-label="Open files">
              {tabs.map((path, index) => (
                <div key={path} className="workspace-editor-tab" data-active={file === path && !change}
                  onContextMenu={(event) => openFileMenu(path, event)}>
                  <button type="button" title={path} aria-pressed={file === path && !change} onClick={() => openFile(path)}>
                    <WorkspacePathIcon path={path} size={14} /> {fileName(path)}
                  </button>
                  <button type="button" className="icon-button" aria-label={`Close ${path}`} onClick={() => closeTab(path, index)}>
                    <X size={13} />
                  </button>
                </div>
              ))}
            </nav>
          )}
          {change ? (
            <>
              <div className="workspace-files-toolbar">
                {!expanded && <button className="icon-button" aria-label="Back to changes" onClick={() => setChange(undefined)}><ArrowLeft size={15} /></button>}
                <WorkspacePathIcon path={change} />
                <code title={change}>{change}</code>
                <span className="workspace-file-label">Diff</span>
              </div>
              <WorkspaceDiffPreview sessionId={sessionId} path={change} revision={revision} expanded={expanded} />
            </>
          ) : preview ?? <p className="workspace-editor-empty">Open a file to preview it.</p>}
        </div>
      </div>
      {tabMenu && (
        <div ref={tabMenuRef} className="workspace-tab-menu" role="menu"
          aria-label={`Actions for ${fileName(tabMenu.path)}`}
          style={{ left: tabMenu.x, top: tabMenu.y }}>
          <button type="button" role="menuitem" onClick={closeAllTabs}>Close all</button>
          <button type="button" role="menuitem" disabled={tabMenu.index < 0 || tabMenu.index >= tabs.length - 1}
            onClick={() => closeTabsToRight(tabMenu.index)}>Close all on the right</button>
        </div>
      )}
    </dialog>
  );
}

function ChangesListing({ sessionId, selected, onOpen }: {
  sessionId: string;
  selected?: string;
  onOpen: (path: string) => void;
}) {
  const [result, setResult] = useState<Awaited<ReturnType<typeof getWorkspaceChanges>>>();
  const [error, setError] = useState("");
  useEffect(() => {
    const controller = new AbortController();
    void getWorkspaceChanges(sessionId, controller.signal).then(
      (data) => { if (!controller.signal.aborted) setResult(data); },
      (failure) => { if (!controller.signal.aborted) setError(failure instanceof Error ? failure.message : String(failure)); },
    );
    return () => controller.abort();
  }, [sessionId]);
  return (
    <div className="workspace-changes-list" aria-label="Changed files">
      {error ? <p role="alert">{error}</p>
        : !result ? <p role="status">Loading changes…</p>
        : !result.is_git_repo ? <p>Git changes are unavailable in this workspace.</p>
        : !result.changes.length ? <p>No changes against HEAD.</p>
        : result.changes.map(({ path, status }) => (
          <button type="button" key={path} aria-current={selected === path ? "true" : undefined}
            title={path} onClick={() => onOpen(path)}>
            <WorkspacePathIcon path={path} />
            <span className="workspace-change-path">{path}</span>
            <span className="workspace-change-status" data-status={status}>{status}</span>
          </button>
        ))}
      {result?.truncated && <p>Some changes are not shown. Refresh to check again.</p>}
    </div>
  );
}

function QuickOpen({ input, sessionId, onOpen }: {
  input: React.RefObject<HTMLInputElement | null>;
  sessionId: string;
  onOpen: (path: string) => void;
}) {
  const [query, setQuery] = useState("");
  const [result, setResult] = useState<{ query: string; paths: string[]; error?: string }>();
  const needle = query.trim();
  useEffect(() => {
    if (!needle) return;
    const controller = new AbortController();
    const timer = window.setTimeout(() => {
      void searchWorkspacePaths(sessionId, needle, controller.signal).then(
        (paths) => { if (!controller.signal.aborted) setResult({ query: needle, paths }); },
        (failure) => {
          if (!controller.signal.aborted) setResult({ query: needle, paths: [], error: failure.message ?? String(failure) });
        },
      );
    }, 150);
    return () => {
      window.clearTimeout(timer);
      controller.abort();
    };
  }, [sessionId, needle]);

  const current = result?.query === needle ? result : undefined;
  function select(path: string) {
    onOpen(path);
    setQuery("");
    setResult(undefined);
    input.current?.focus();
  }

  return (
    <div className="workspace-quick-open">
      <form onSubmit={(event) => {
        event.preventDefault();
        if (current?.paths[0]) select(current.paths[0]);
      }}>
        <Search size={15} aria-hidden="true" />
        <input ref={input} type="search" aria-label="Find files by name or path"
          placeholder="Find a file…" value={query} maxLength={4096}
          onChange={(event) => setQuery(event.target.value)} />
      </form>
      {needle && (
        <div className="workspace-file-list workspace-search-results" aria-label="Matching files">
          {current?.paths.map((path) => (
            <button type="button" key={path} title={path} onClick={() => select(path)}>
              <WorkspacePathIcon path={path} /><span>{path}</span>
            </button>
          ))}
          {!current && <p role="status">Searching…</p>}
          {current?.error && <p role="alert">{current.error}</p>}
          {current && !current.error && !current.paths.length && <p role="status">No matching files.</p>}
        </div>
      )}
    </div>
  );
}

function useFileData(sessionId: string, path: string, preview: boolean, offset: number, enabled = true) {
  const [data, setData] = useState<Awaited<ReturnType<typeof inspectSessionFiles>>>();
  const [error, setError] = useState("");
  useEffect(() => {
    if (!enabled) return;
    const controller = new AbortController();
    void inspectSessionFiles(sessionId, path, preview, offset, controller.signal).then(
      (result) => { if (!controller.signal.aborted) setData(result); },
      (failure) => { if (!controller.signal.aborted) setError(failure.message ?? String(failure)); },
    );
    return () => controller.abort();
  }, [enabled, sessionId, path, preview, offset]);
  return { data, error };
}

function FolderListing({ sessionId, path, offset, selected, onOpen, onFileMenu, onAutoOpen, onPage }: Location & {
  sessionId: string;
  selected?: string;
  onOpen: (entry: string) => void;
  onFileMenu?: (path: string, event: ReactMouseEvent) => void;
  onAutoOpen?: (path: string) => void;
  onPage: (offset: number) => void;
}) {
  const { data, error } = useFileData(sessionId, path, false, offset);
  useEffect(() => {
    if (!data || !onAutoOpen) return;

    const controller = new AbortController();
    const firstFile = (entries: string[] = []) => entries.find((entry) => !entry.endsWith("/"));
    const first = firstFile(data.entries);
    if (first) {
      onAutoOpen(first);
      return;
    }

    async function findOnLaterPages(next: number | null | undefined) {
      while (next != null && !controller.signal.aborted) {
        const page = await inspectSessionFiles(sessionId, path, false, next, controller.signal);
        const file = firstFile(page.entries);
        if (file && !controller.signal.aborted) {
          onAutoOpen?.(file);
          return;
        }
        next = page.next_offset;
      }
    }

    void findOnLaterPages(data.next_offset).catch(() => {
      // The listing remains usable if automatic selection cannot load a later page.
    });
    return () => controller.abort();
  }, [data, onAutoOpen, path, sessionId]);
  if (error) return <p className="workspace-file-status" role="alert">{error}</p>;
  if (!data) return <p className="workspace-file-status" role="status">Loading…</p>;

  const next = data.next_offset;
  const entries = data.entries ?? [];
  return (
    <div className="workspace-file-list">
      {entries.map((entry) => {
        const directory = entry.endsWith("/");
        const name = fileName(entry);
        return (
          <button key={entry} className={directory ? "folder-entry" : undefined}
            aria-current={entry === selected ? "true" : undefined} title={name} onClick={() => onOpen(entry)}
            onContextMenu={directory ? undefined : (event) => onFileMenu?.(entry, event)}>
            <WorkspacePathIcon path={entry} /><span>{name}</span>
            {directory && <ChevronRight size={13} />}
          </button>
        );
      })}
      {!entries.length && <p>{offset ? "No more files" : "Empty folder"}</p>}
      {(offset > 0 || next != null) && (
        <div>
          {offset > 0 && <button className="secondary-button" onClick={() => onPage(Math.max(0, offset - 100))}>Previous</button>}
          {next != null && <button className="secondary-button" onClick={() => onPage(next)}>Next</button>}
        </div>
      )}
    </div>
  );
}

function FilePreview({ sessionId, path, onBack, onOpen }: {
  sessionId: string;
  path: string;
  onBack?: () => void;
  onOpen: (path: string) => void;
}) {
  const image = isImagePath(path);
  const { data, error } = useFileData(sessionId, path, !image, 0, !image);
  const [raw, setRaw] = useState(false);
  const markdown = /\.(?:md|markdown|mdown|mkd)$/i.test(path);
  const preview = markdown && !raw;
  const content = data?.content ?? "";

  return (
    <>
      <div className="workspace-files-toolbar">
        {onBack && (
          <button className="icon-button" aria-label="Back to folder" title="Back to folder" onClick={onBack}>
            <ArrowLeft size={15} />
          </button>
        )}
        <WorkspacePathIcon path={path} />
        <code title={path}>{path}</code>
        {markdown && (
          <div className="workspace-preview-mode" role="group" aria-label="Markdown view">
            <button type="button" aria-pressed={!raw} onClick={() => setRaw(false)}>Preview</button>
            <button type="button" aria-pressed={raw} onClick={() => setRaw(true)}>Raw</button>
          </div>
        )}
      </div>
      {image ? <ImagePreview sessionId={sessionId} path={path} />
        : error ? <p className="workspace-file-status" role="alert">{error}</p>
        : !data ? <p className="workspace-file-status" role="status">Loading…</p>
        : !content ? <p className="workspace-file-status">Empty file</p>
        : preview ? (
          <MarkdownPreviewBoundary path={path} content={content}>
            <Suspense fallback={<p className="workspace-file-status" role="status">Loading preview…</p>}>
              <WorkspaceMarkdown content={content} path={path} onOpen={onOpen}
                imageUrl={(target) => workspaceImageUrl(sessionId, target)} />
            </Suspense>
          </MarkdownPreviewBoundary>
        ) : <SourcePreview path={path} content={content} />}
    </>
  );
}

function ImagePreview({ sessionId, path }: { sessionId: string; path: string }) {
  const [attempt, setAttempt] = useState(0);
  const [status, setStatus] = useState<"loading" | "ready" | "error">("loading");
  const src = `${workspaceImageUrl(sessionId, path)}${attempt ? `&retry=${attempt}` : ""}`;

  useEffect(() => {
    if (status !== "error" || attempt !== 0) return;
    const timer = window.setTimeout(() => {
      setStatus("loading");
      setAttempt(1);
    }, 250);
    return () => window.clearTimeout(timer);
  }, [attempt, status]);

  function retry() {
    setStatus("loading");
    setAttempt((value) => value + 1);
  }

  return (
    <div className="workspace-image-preview">
      {status === "loading" && <p className="workspace-file-status" role="status">Loading image…</p>}
      {status === "error" && (
        <div className="workspace-image-error">
          <p className="workspace-file-status" role="alert">
            Couldn’t render this image. The file may be corrupt or use an unsupported format.
          </p>
          <button type="button" className="secondary-button" onClick={retry}>Retry</button>
        </div>
      )}
      {status !== "error" && (
        <img
          key={attempt}
          src={src}
          alt={fileName(path)}
          style={status === "loading" ? { display: "none" } : undefined}
          onLoad={() => setStatus("ready")}
          onError={() => setStatus("error")}
        />
      )}
    </div>
  );
}

class MarkdownPreviewBoundary extends Component<{
  path: string;
  content: string;
  children: ReactNode;
}> {
  state = { failed: false };

  static getDerivedStateFromError() {
    return { failed: true };
  }

  render() {
    if (!this.state.failed) return this.props.children;
    return (
      <>
        <p className="workspace-file-status" role="alert">Markdown preview unavailable. Showing source.</p>
        <SourcePreview path={this.props.path} content={this.props.content} />
      </>
    );
  }
}

function SourcePreview({ path, content }: { path: string; content: string }) {
  const lines = useMemo(() => sourceLines(path, content), [path, content]);
  return (
    <pre className="workspace-file-preview" tabIndex={0} aria-label={path}>
      {lines.map((tokens, index) => (
        <span key={index} className="workspace-code-line" data-line={index + 1}>
          {tokens.map((token, tokenIndex) => token.className
            ? <span key={tokenIndex} className={token.className}>{token.text}</span>
            : token.text)}
        </span>
      ))}
    </pre>
  );
}
