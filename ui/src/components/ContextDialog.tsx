import { useEffect, useId, useRef, useState } from "react";
import { RefreshCw, X } from "lucide-react";
import { getSessionContext } from "../api/client";
import type { SessionContextResponse } from "../api/types";
import type { ContextSnapshot } from "../types";

export function ContextDialog({ sessionId, snapshot, onClose }: {
  sessionId: string;
  snapshot?: ContextSnapshot | null;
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

  const count = (value: number | null) => value?.toLocaleString() ?? "Unmeasured";
  const suggestion = data?.compaction_suggested;
  const suggestionLabel = suggestion == null ? "Unmeasured" : suggestion ? "Suggested" : "No suggestion";
  const measurement = snapshot && data?.model === snapshot.model
    && data.context_window === snapshot.context_window ? snapshot : null;
  return (
    <dialog ref={dialog} className="settings-dialog context-dialog"
      aria-labelledby={titleId}
      onCancel={(event) => { event.preventDefault(); onClose(); }}
      onClick={(event) => { if (event.target === dialog.current) onClose(); }}>
      <div className="dialog-heading">
        <h2 id={titleId}>Session context</h2>
        <button className="icon-button" onClick={onClose} aria-label="Close context dialog" autoFocus><X size={18} /></button>
      </div>
      {loading && <p role="status">Loading context…</p>}
      {error && <p className="field-error" role="alert">Could not load context: {error}</p>}
      {data && (
        <dl className="context-dialog-stats">
          <div className="context-dialog-capacity">
            <dt>Total context window</dt>
            <dd>{count(data.context_window)}{data.context_window != null && <span> tokens</span>}</dd>
            {measurement && (
              <dd className="context-dialog-fill">
                <meter min={0} max={measurement.context_window}
                  value={Math.min(measurement.used_tokens, measurement.context_window)}
                  aria-label="Last measured context usage"
                  aria-valuetext={`${count(measurement.used_tokens)} of ${count(measurement.context_window)} tokens`} />
                <span>{measurement.occupancy_percent.toLocaleString(undefined, { maximumFractionDigits: 1 })}% used</span>
              </dd>
            )}
          </div>
          <div className="context-dialog-stat">
            <dt>Cumulative input tokens</dt>
            <dd>{count(data.cumulative_input_tokens)}</dd>
          </div>
          <div className="context-dialog-stat">
            <dt>Cumulative output tokens</dt>
            <dd>{count(data.cumulative_output_tokens)}</dd>
          </div>
          <div className="context-dialog-meta">
            <dt>Model</dt><dd>{data.model}</dd>
          </div>
          <div className="context-dialog-meta">
            <dt>Compaction suggestion</dt>
            <dd><span className={suggestion ? "context-suggestion context-suggestion-active" : "context-suggestion"}>
              {suggestionLabel}
            </span></dd>
          </div>
        </dl>
      )}
      <div className="dialog-footer">
        <button className="secondary-button" disabled={loading} onClick={() => { setLoading(true); setError(""); setData(null); setRefresh((value) => value + 1); }}><RefreshCw size={14} />{error ? "Retry" : "Refresh"}</button>
        <button className="secondary-button" onClick={onClose}>Close</button>
      </div>
    </dialog>
  );
}
