import { useEffect, useMemo, useState } from "react";
import { getWorkspaceDiff, type WorkspaceDiff } from "../../api/client";
import "./WorkspaceDiffPreview.css";

type DiffLine = {
  text: string;
  kind: "meta" | "hunk" | "add" | "remove" | "context";
  oldNumber?: number;
  newNumber?: number;
};

function parseDiff(diff: string): DiffLine[] {
  let oldNumber = 0;
  let newNumber = 0;
  let inHunk = false;
  const lines = diff.split("\n");
  if (lines.at(-1) === "") lines.pop();
  return lines.map((line) => {
    const hunk = /^@@ -(\d+)(?:,\d+)? \+(\d+)(?:,\d+)? @@/.exec(line);
    if (hunk) {
      oldNumber = Number(hunk[1]);
      newNumber = Number(hunk[2]);
      inHunk = true;
      return { text: line, kind: "hunk" };
    }
    if (line.startsWith("diff --git ")) inHunk = false;
    if (!inHunk) return { text: line, kind: "meta" };
    if (line.startsWith("+")) return { text: line, kind: "add", newNumber: newNumber++ };
    if (line.startsWith("-")) return { text: line, kind: "remove", oldNumber: oldNumber++ };
    if (line.startsWith(" ")) {
      return { text: line, kind: "context", oldNumber: oldNumber++, newNumber: newNumber++ };
    }
    return { text: line, kind: "meta" };
  });
}

type SplitRow = { left?: DiffLine; right?: DiffLine; header?: DiffLine };

function splitDiff(lines: DiffLine[]): SplitRow[] {
  const rows: SplitRow[] = [];
  for (let i = 0; i < lines.length;) {
    const line = lines[i];
    if (line.kind === "context") {
      rows.push({ left: line, right: line });
      i++;
    } else if (line.kind === "remove" || line.kind === "add") {
      const removed: DiffLine[] = [];
      const added: DiffLine[] = [];
      while (i < lines.length && (lines[i].kind === "remove" || lines[i].kind === "add")) {
        const change = lines[i++];
        (change.kind === "remove" ? removed : added).push(change);
      }
      for (let j = 0; j < Math.max(removed.length, added.length); j++) {
        rows.push({ left: removed[j], right: added[j] });
      }
    } else {
      rows.push({ header: line });
      i++;
    }
  }
  return rows;
}

function SplitCell({ line, side }: { line?: DiffLine; side: "left" | "right" }) {
  const number = side === "left" ? line?.oldNumber : line?.newNumber;
  return (
    <div className={`workspace-split-cell workspace-split-${line?.kind ?? "empty"}`}>
      <span className="workspace-diff-number" aria-hidden="true">{number}</span>
      <span className="workspace-split-text">{line ? line.text.slice(1) || " " : " "}</span>
    </div>
  );
}

export function WorkspaceDiffPreview({ sessionId, path, revision = 0, expanded }: {
  sessionId: string; path: string; revision?: number; expanded: boolean;
}) {
  const [preferredMode, setPreferredMode] = useState<"split" | "unified">();
  const mode = preferredMode ?? (expanded ? "split" : "unified");
  const requestKey = JSON.stringify([sessionId, path, revision]);
  const [response, setResponse] = useState<{
    key: string; result?: WorkspaceDiff; error?: string;
  }>();
  useEffect(() => {
    const controller = new AbortController();
    void getWorkspaceDiff(sessionId, path, controller.signal).then(
      (result) => { if (!controller.signal.aborted) setResponse({ key: requestKey, result }); },
      (reason: unknown) => {
        if (!controller.signal.aborted) {
          setResponse({ key: requestKey, error: reason instanceof Error ? reason.message : String(reason) });
        }
      },
    );
    return () => controller.abort();
  }, [sessionId, path, requestKey]);
  const { result, error } = response?.key === requestKey ? response : {};
  const lines = useMemo(() => parseDiff(result?.diff ?? ""), [result?.diff]);
  const rows = useMemo(() => splitDiff(lines), [lines]);
  if (error) return <p className="workspace-file-status" role="alert">Couldn’t load diff. {error}</p>;
  if (!result) return <p className="workspace-file-status" role="status">Loading diff…</p>;
  if (result.kind !== "text" || !lines.length) {
    return <p className="workspace-file-status" role="status">
      {result.reason || (result.kind === "binary" ? "Binary files cannot be shown as text." : "No text changes to display.")}
    </p>;
  }
  return (
    <div className="workspace-diff">
      {result.truncated && <p className="workspace-file-status" role="status">Diff truncated at the size limit.</p>}
      <div className="workspace-diff-modes" role="group" aria-label="Diff layout">
        <button type="button" aria-pressed={mode === "split"} onClick={() => setPreferredMode("split")}>Split</button>
        <button type="button" aria-pressed={mode === "unified"} onClick={() => setPreferredMode("unified")}>Unified</button>
      </div>
      {mode === "split" ? (
        <div className="workspace-split-diff" tabIndex={0} aria-label={`Side-by-side diff for ${path}`}>
          <div className="workspace-split-heading"><span>Original</span><span>Working tree</span></div>
          {rows.map((row, index) => row.header ? (
            <div key={index} className={`workspace-split-header workspace-diff-${row.header.kind}`}>{row.header.text}</div>
          ) : (
            <div key={index} className="workspace-split-row">
              <SplitCell line={row.left} side="left" />
              <SplitCell line={row.right} side="right" />
            </div>
          ))}
        </div>
      ) : (
      <pre tabIndex={0} aria-label={`Diff for ${path}`}>
        {lines.map((line, index) => (
          <span className={`workspace-diff-line workspace-diff-${line.kind}`} key={index}>
            <span className="workspace-diff-number" aria-hidden="true">{line.oldNumber}</span>
            <span className="workspace-diff-number" aria-hidden="true">{line.newNumber}</span>
            <span className="workspace-diff-text">{line.text || " "}</span>
          </span>
        ))}
      </pre>
      )}
    </div>
  );
}
