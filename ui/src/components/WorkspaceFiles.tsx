import { useEffect, useState } from "react";
import { ArrowLeft, ChevronRight, FileCode2, FileText, Folder, RefreshCw, X } from "lucide-react";
import { inspectSessionFiles } from "../api/client";

interface Location {
  path: string;
  offset: number;
}

interface Props {
  sessionId: string;
  onClose: () => void;
}

export function WorkspaceFiles({ sessionId, onClose }: Props) {
  const [folders, setFolders] = useState<Location[]>([{ path: ".", offset: 0 }]);
  const [file, setFile] = useState<string>();
  const [revision, setRevision] = useState(0);
  const folder = folders[folders.length - 1];
  const path = file ?? folder.path;
  const offset = file ? 0 : folder.offset;
  const back = () => {
    if (file) setFile(undefined);
    else setFolders((stack) => stack.slice(0, -1));
  };
  const changePage = (next: number) => {
    setFolders((stack) => [...stack.slice(0, -1), { path, offset: next }]);
  };
  const open = (entry: string) => {
    if (entry.endsWith("/")) {
      setFolders((stack) => [...stack, { path: entry.slice(0, -1), offset: 0 }]);
    } else {
      setFile(entry);
    }
  };

  return (
    <aside id="workspace-files-panel" className="workspace-files" aria-labelledby="workspace-files-title">
      <div className="workspace-files-heading">
        <h2 id="workspace-files-title">Workspace files</h2>
        <button className="icon-button" onClick={() => setRevision((value) => value + 1)} aria-label="Refresh files" title="Refresh">
          <RefreshCw size={15} />
        </button>
        <button className="icon-button" onClick={onClose} aria-label="Close workspace files" title="Close">
          <X size={16} />
        </button>
      </div>
      <div className="workspace-files-toolbar">
        <button className="icon-button" onClick={back} disabled={path === "."} aria-label="Parent folder" title="Back">
          <ArrowLeft size={15} />
        </button>
        <code title={path}>{path === "." ? "Workspace root" : path}</code>
      </div>
      <FileView key={JSON.stringify([sessionId, path, offset, revision])}
        sessionId={sessionId} path={path} offset={offset} preview={Boolean(file)}
        onOpen={open} onPage={changePage} />
    </aside>
  );
}

function FileView({ sessionId, path, offset, preview, onOpen, onPage }: Location & {
  sessionId: string;
  preview: boolean;
  onOpen: (entry: string) => void;
  onPage: (offset: number) => void;
}) {
  const [data, setData] = useState<Awaited<ReturnType<typeof inspectSessionFiles>>>();
  const [error, setError] = useState("");
  useEffect(() => {
    const controller = new AbortController();
    inspectSessionFiles(sessionId, path, preview, offset, controller.signal).then(
      (result) => { if (!controller.signal.aborted) setData(result); },
      (failure) => { if (!controller.signal.aborted) setError(failure.message ?? String(failure)); },
    );
    return () => controller.abort();
  }, [sessionId, path, preview, offset]);

  if (error) return <p role="alert">{error}</p>;
  if (!data) return <p role="status">Loading…</p>;
  if (preview) return data.content
    ? <pre className="workspace-file-preview">{data.content}</pre>
    : <p>Empty file</p>;

  const next = data.next_offset;
  const entries = data.entries ?? [];
  return (
    <div className="workspace-file-list">
      {entries.map((entry) => {
        const directory = entry.endsWith("/");
        const Icon = directory ? Folder : /\.(py|ts|tsx|js|jsx|rs|css|html|json|go|sh)$/i.test(entry) ? FileCode2 : FileText;
        const name = entry.split("/").filter(Boolean).at(-1);
        return (
          <button key={entry} className={directory ? "folder-entry" : undefined} title={name} onClick={() => onOpen(entry)}>
            <Icon size={15} /><span>{name}</span>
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
