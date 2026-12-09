import { useEffect, useId, useRef, useState } from "react";
import { RefreshCw, X } from "lucide-react";
import { getSessionContext } from "../api/client";
import type { SessionContextResponse } from "../api/types";

export function ContextDialog({ sessionId, onClose }: {
  sessionId: string;
  onClose: () => void;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const titleId = useId();
  const [data, setData] = useState<SessionContextResponse | null>(null);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);
  const [refresh, setRefresh] = useState(0);

  useEffect(() => {
    const element = dialog.current;
    element?.showModal();
    return () => element?.close();
  }, []);

  useEffect(() => {
    let active = true;
    void getSessionContext(sessionId)
      .then((result) => { if (active) setData(result); })
      .catch((cause: unknown) => {
        if (active) setError(cause instanceof Error ? cause.message : String(cause));
      })
      .finally(() => { if (active) setLoading(false); });
    return () => { active = false; };
  }, [sessionId, refresh]);

  const context = data?.context;
  const count = (value: number) => value.toLocaleString();
  return (
    <dialog ref={dialog} className="settings-dialog context-dialog"
      aria-labelledby={titleId}
      onCancel={(event) => { event.preventDefault(); onClose(); }}
      onClick={(event) => { if (event.target === dialog.current) onClose(); }}>
      <div className="dialog-heading">
        <div><span className="eyebrow">CURRENT SESSION</span><h2 id={titleId}>Context usage</h2></div>
        <button className="icon-button" onClick={onClose} aria-label="Close context dialog" autoFocus><X size={18} /></button>
      </div>
      {loading && <p role="status">Loading context…</p>}
      {error && <p className="field-error" role="alert">Could not load context: {error}</p>}
      {data?.status === "unmeasured" && <p>No context measurement yet. Send a message to measure usage; capacity and utilization are currently unknown.</p>}
      {context && <>
        <p className="context-dialog-summary"><strong>{context.occupancy_percent.toFixed(1)}%</strong> of context used</p>
        <progress className="context-dialog-progress" max={context.context_window}
          value={Math.min(context.used_tokens, context.context_window)}
          aria-label={`${context.occupancy_percent.toFixed(1)}% context used`} />
        <dl className="context-dialog-details">
          <dt>Used / total tokens</dt><dd>{count(context.used_tokens)} / {count(context.context_window)}</dd>
          <dt>Input tokens</dt><dd>{count(context.input_tokens)}</dd>
          <dt>Output tokens</dt><dd>{count(context.output_tokens)}</dd>
          <dt>Remaining capacity</dt><dd>{count(Math.max(0, context.context_window - context.used_tokens))}</dd>
          <dt>Reserved output</dt><dd>{count(context.reserved_output)}</dd>
          <dt>Compaction threshold</dt><dd>{count(context.threshold_tokens)} tokens</dd>
          <dt>Maximum input before pause</dt><dd>{count(context.max_input_tokens)}</dd>
          <dt>Compaction required</dt><dd>{context.compaction_required ? "Yes — generation paused" : "No"}</dd>
          <dt>Model</dt><dd>{context.model}</dd>
          <dt>Measurement</dt><dd>{context.measurement === "preflight" ? "Before generation" : "Last model call"}</dd>
        </dl>
        <p className="context-dialog-note">Last saved measurement, not a live count. New messages, tool results, or an active response may change usage. Reserved output is headroom, not used tokens.</p>
      </>}
      <div className="dialog-footer">
        <button className="secondary-button" disabled={loading} onClick={() => { setLoading(true); setError(""); setData(null); setRefresh((value) => value + 1); }}><RefreshCw size={14} />{error ? "Retry" : "Refresh"}</button>
        <button className="secondary-button" onClick={onClose}>Close</button>
      </div>
    </dialog>
  );
}
