import { useEffect, useState } from "react";
import { Folder, FileText, RefreshCw, ArrowLeft, X } from "lucide-react";
import { inspectSessionFiles } from "../api/client";

export function WorkspaceFiles({ sessionId, onClose }: { sessionId: string; onClose: () => void }) {
  const [path, setPath] = useState(".");
  const [preview, setPreview] = useState(false);
  const [offset, setOffset] = useState(0);
  const [revision, setRevision] = useState(0);
  const [data, setData] = useState<Awaited<ReturnType<typeof inspectSessionFiles>>>();
  const [error, setError] = useState("");
  useEffect(() => {
    const controller = new AbortController();
    setData(undefined);
    setError("");
    inspectSessionFiles(sessionId, path, preview, offset, controller.signal).then(
      (result) => { if (!controller.signal.aborted) setData(result); },
      (failure) => { if (!controller.signal.aborted) setError(String(failure)); },
    );
    return () => controller.abort();
  }, [sessionId, path, preview, offset, revision]);
  const navigate = (next: string, file = false) => {
    setPath(next);
    setPreview(file);
    setOffset(0);
  };
  return <aside id="workspace-files-panel" className="workspace-files" aria-labelledby="workspace-files-title">
    <div className="workspace-files-heading">
      <h2 id="workspace-files-title">Workspace files</h2>
      <button type="button" className="icon-button" onClick={onClose} aria-label="Close workspace files">
        <X size={16} />
      </button>
    </div>
    <div className="workspace-files-toolbar">
      <button type="button" className="icon-button" onClick={() => navigate(path.split("/").slice(0, -1).join("/") || ".")} disabled={path === "."} aria-label="Parent folder"><ArrowLeft size={14} /></button>
      <code title={path}>{path === "." ? "Workspace root" : path}</code>
      <button type="button" className="icon-button" onClick={() => setRevision((value) => value + 1)} aria-label="Refresh files"><RefreshCw size={14} /></button>
    </div>
    {error ? <p role="alert">{error}</p> : !data ? <p>Loading…</p> : preview
      ? <pre className="workspace-file-preview">{data.content}</pre>
      : <div className="workspace-file-list">
        {data.entries?.map((entry) => <button type="button" key={entry} onClick={() => navigate(entry.replace(/\/$/, ""), !entry.endsWith("/"))}>
          {entry.endsWith("/") ? <Folder size={14} /> : <FileText size={14} />}
          {entry.split("/").filter(Boolean).at(-1)}
        </button>)}
        {data.entries?.length === 0 && <p>Empty folder</p>}
        <div>
          {offset > 0 && <button type="button" className="secondary-button" onClick={() => setOffset(Math.max(0, offset - 100))}>Previous</button>}
          {data.next_offset != null && <button type="button" className="secondary-button" onClick={() => setOffset(data.next_offset!)}>Next</button>}
        </div>
      </div>}
  </aside>;
}
