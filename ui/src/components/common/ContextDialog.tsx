import { useEffect, useId, useRef, useState } from "react";
import { ArrowDownLeft, ArrowUpRight, CircleCheck, CircleHelp, RefreshCw, TriangleAlert, X } from "lucide-react";
import { getSessionContext } from "../../api/client";
import type { SessionContextResponse } from "../../api/types";
import type { ContextSnapshot } from "../../types";

function clampPercent(value: number) {
  return Math.max(0, Math.min(100, value));
}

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
  const measurement = snapshot ?? null;
  const window = measurement?.context_window ?? data?.context_window ?? null;
  const used = measurement?.used_tokens ?? 0;
  const reserved = measurement?.reserved_output ?? 0;
  const usedPercent = measurement && window ? (100 * used) / window : null;
  const reservedPercent = measurement && window ? (100 * reserved) / window : 0;
  const left = measurement && window ? Math.max(0, window - used - reserved) : null;
  const usedBar = usedPercent == null ? 0 : clampPercent(usedPercent);
  const reservedBar = Math.min(100 - usedBar, clampPercent(reservedPercent));
  const overBy = measurement && window ? Math.max(0, used + reserved - window) : 0;
  const threshold = measurement && measurement.threshold_tokens <= measurement.context_window
    ? measurement.threshold_tokens
    : null;
  const thresholdPercent = threshold != null && window ? clampPercent((100 * threshold) / window) : null;
  const pressure = usedPercent ?? 0;
  const level = measurement?.compaction_required || pressure >= 90 ? "critical" : pressure >= 75 ? "warning" : "ok";
  const percentLabel = usedPercent == null
    ? null
    : `${usedPercent.toLocaleString(undefined, { maximumFractionDigits: 1 })}%`;
  const suggestion = data?.compaction_suggested ?? measurement?.compaction_required;
  const Status = suggestion == null ? CircleHelp : suggestion ? TriangleAlert : CircleCheck;
  const total = data ? data.cumulative_input_tokens + data.cumulative_output_tokens : 0;
  const meterLabel = measurement && window
    ? `${usedPercent?.toFixed(1)}% of the context window used: ${count(used)} of ${count(window)} tokens, ${count(left)} left${reserved ? `, ${count(reserved)} reserved for the response` : ""}`
    : "Context window usage";

  return (
    <dialog ref={dialog} className="settings-dialog context-dialog"
      aria-labelledby={titleId}
      onCancel={(event) => { event.preventDefault(); onClose(); }}
      onClick={(event) => { if (event.target === dialog.current) onClose(); }}>
      <div className="dialog-heading">
        <h2 id={titleId}>Session context</h2>
        <button className="icon-button" onClick={onClose} aria-label="Close context dialog" autoFocus><X size={18} /></button>
      </div>
      {error && <p className="field-error" role="alert">Could not load context: {error}</p>}
      <section className="context-map" aria-label="Context window usage">
        {measurement ? (
          <>
            <div className="context-usage">
              <div>
                <span className="context-usage-label">Context used</span>
                <div className="context-usage-numbers">
                  <strong>{count(used)}</strong>
                  <span>of {count(window)} tokens</span>
                </div>
              </div>
              {percentLabel && <span className="context-percent" data-level={level}>{percentLabel}</span>}
            </div>
            <div className="context-meter" role="img" aria-label={meterLabel}>
              {used > 0 && <span className="context-meter-used" data-level={level} style={{ width: `${usedBar}%` }} />}
              {reserved > 0 && <span className="context-meter-reserved" style={{ width: `${reservedBar}%` }} />}
              {thresholdPercent != null && thresholdPercent > 0 && thresholdPercent < 100 && (
                <span className="context-meter-threshold" style={{ left: `${thresholdPercent}%` }}
                  title={`Compaction threshold: ${count(threshold)} tokens`} />
              )}
            </div>
            <div className="context-legend">
              <span><i className="context-swatch used" data-level={level} />Used {count(used)}</span>
              {reserved > 0 && <span><i className="context-swatch reserved" />Reserved {count(reserved)}</span>}
              <span><i className="context-swatch free" />Left {count(left)}</span>
              {threshold != null && <span><i className="context-swatch threshold" />Compacts at {count(threshold)}</span>}
            </div>
            {overBy > 0 && (
              <p className="context-over" role="alert">
                Used plus reserved response tokens exceed the window by {count(overBy)} tokens.
              </p>
            )}
            {measurement.input_tokens > 0 && (
              <p className="context-footprint">
                {measurement.measurement === "preflight" ? "Next request" : "Last request footprint"}: {count(measurement.input_tokens)} input
                {measurement.output_tokens > 0 ? ` + ${count(measurement.output_tokens)} output` : ""}
                {measurement.measurement === "preflight"
                  ? measurement.count_source === "provider_exact_count" ? " · provider token count" : " · local estimate"
                  : ""}
              </p>
            )}
          </>
        ) : (
          <div className="context-empty">
            <strong>{window != null ? `${count(window)} token window` : "No context measurement yet"}</strong>
            <span>
              {loading && !data
                ? "Loading context…"
                : "Send a message in this session to measure how much of the window the next request will use."}
            </span>
          </div>
        )}
      </section>
      <div className="context-decision" data-suggested={suggestion}>
        <Status size={16} />
        {suggestion == null ? "Compaction not yet assessed" : suggestion ? "Compaction recommended" : "No compaction needed"}
      </div>
      {data && (
        <>
          <h3 className="eyebrow">Session totals</h3>
          <p className="context-note">Cumulative across every model call in this session — not the current window.</p>
          <dl className="context-totals">
            <div><dt><ArrowDownLeft size={15} />Input</dt><dd>{count(data.cumulative_input_tokens)}</dd></div>
            <div><dt><ArrowUpRight size={15} />Output</dt><dd>{count(data.cumulative_output_tokens)}</dd></div>
            <div><dt>Total</dt><dd>{count(total)}</dd></div>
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
