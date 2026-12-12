import { useEffect, useId, useRef, useState } from "react";
import { ArrowDownLeft, ArrowUpRight, CircleCheck, CircleHelp, TriangleAlert, RefreshCw, X } from "lucide-react";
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
  const Status = suggestion == null ? CircleHelp : suggestion ? TriangleAlert : CircleCheck;
  const measurement = snapshot && data?.model === snapshot.model
    && data.context_window === snapshot.context_window ? snapshot : null;
  const remaining = measurement && Math.max(0, measurement.context_window - measurement.used_tokens);
  const percent = measurement?.occupancy_percent ?? 0;
  return (
    <dialog ref={dialog} className="settings-dialog context-dialog"
      aria-labelledby={titleId}
      onCancel={(event) => { event.preventDefault(); onClose(); }}
      onClick={(event) => { if (event.target === dialog.current) onClose(); }}>
      <div className="dialog-heading">
        <h2 id={titleId}>Session context</h2>
        <button className="icon-button" onClick={onClose} aria-label="Close context dialog" autoFocus><X size={18} /></button>
      </div>
      {loading && !data && <p role="status">Loading context…</p>}
      {error && <p className="field-error" role="alert">Could not load context: {error}</p>}
      {data && (
        <>
          <section className="context-map" aria-label="Last measured context window">
            <div className="context-headroom">
              <div>
                <strong>{count(remaining ?? data.context_window)}</strong>
                {data.context_window != null && (measurement ? " tokens left" : " tokens total")}
              </div>
              {measurement && <span>{percent.toLocaleString(undefined, { maximumFractionDigits: 1 })}% used</span>}
            </div>
            {measurement ? (
              <>
                <div className="context-pixels" aria-hidden="true">
                  {Array.from({ length: 100 }, (_, index) => (
                    <i key={index} style={{ backgroundSize: `${Math.max(0, Math.min(1, percent - index)) * 100}% 100%` }} />
                  ))}
                </div>
                <div className="context-caption">
                  <span>{count(measurement.used_tokens)} of {count(data.context_window)} tokens used</span>
                  <span>1 block = 1%</span>
                </div>
              </>
            ) : <p>Waiting for a context measurement.</p>}
          </section>
          <div className="context-decision" data-suggested={suggestion}>
            <Status size={16} />
            {suggestion == null ? "Compaction not yet assessed" : suggestion ? "Compaction recommended" : "No compaction needed"}
          </div>
          <h3 className="eyebrow">Session totals</h3>
          <dl className="context-totals">
            <div><dt><ArrowDownLeft size={15} />Input tokens</dt><dd>{count(data.cumulative_input_tokens)}</dd></div>
            <div><dt><ArrowUpRight size={15} />Output tokens</dt><dd>{count(data.cumulative_output_tokens)}</dd></div>
          </dl>
          <div className="context-model"><span>Model</span><code>{data.model}</code></div>
        </>
      )}
      <div className="dialog-footer">
        <button className="secondary-button" disabled={loading} onClick={() => { setLoading(true); setError(""); setRefresh((value) => value + 1); }}>
          <RefreshCw size={14} className={loading ? "spin" : ""} />{error ? "Retry" : "Refresh"}
        </button>
        <button className="secondary-button" onClick={onClose}>Close</button>
      </div>
    </dialog>
  );
}
