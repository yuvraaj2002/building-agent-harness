import { useId } from "react";
import type { Session } from "../types";

export function ContextMeter({
  session,
  model,
  busy,
}: {
  session?: Session;
  model: string;
  busy: boolean;
}) {
  const detailId = useId();
  const cloud = true;
  // A whole session's cumulative usage double-counts history. Only the latest
  // model invocation can be used for a recent context footprint measurement.
  const latest = session?.messages.findLast(
    (message) => message.role === "assistant" && message.usage != null,
  );
  const measurementKey = `${session?.id}:${latest?.id}:${latest?.usage?.input_tokens}:${latest?.usage?.output_tokens}`;
  const snapshot = session?.context?.model === model ? session.context : null;
  const limit = snapshot?.context_window ?? null;
  const usage = latest?.usage;
  const measured = snapshot != null || (
    usage?.complete === true && usage.input_tokens != null && usage.output_tokens != null
  );
  const input = snapshot?.input_tokens ?? usage?.input_tokens ?? 0;
  const output = snapshot?.output_tokens ?? usage?.output_tokens ?? 0;
  const used = measured ? input + output : null;
  const fraction = limit && used != null ? used / limit : null;
  const percent = fraction == null ? null : Math.round(fraction * 100);
  const inputShare = limit && measured ? Math.min(input / limit, 1) * 100 : 0;
  const outputShare =
    limit && measured
      ? Math.min(output / limit, Math.max(0, 1 - input / limit)) * 100
      : 0;
  const count = (value: number | null | undefined) =>
    value == null ? "Unavailable" : value.toLocaleString();
  const preflight = snapshot?.measurement === "preflight";
  const summaryLabel = preflight ? (cloud ? "Estimated prompt" : "Preflight context") : "Last measured context";
  const summary = percent == null
    ? "Context usage not measured"
    : `${summaryLabel}: ${percent}% used, ${count(used)} of ${count(limit)} tokens`;
  const paused = snapshot?.compaction_required === true;
  const pendingUser = session?.messages.at(-1)?.role === "user";
  return (
    <span
      className={`context-meter ${paused || (snapshot != null && input > snapshot.max_input_tokens) ? "context-near-limit" : ""}`}
      tabIndex={0}
      role="img"
      aria-label={summary}
      aria-describedby={detailId}
    >
      <span className="context-track" aria-hidden="true">
        <span className="context-input" style={{ width: `${inputShare}%` }} />
        <span className="context-output" style={{ width: `${outputShare}%` }} />
      </span>
      <span>{percent == null ? "Context —" : `~${percent}% context`}</span>
      <span className="context-popover" role="tooltip" id={detailId}>
        <span className="context-popover-heading">
          Context window{" "}
          <span>{preflight ? (cloud ? "preflight estimate" : "preflight") : busy || pendingUser ? "last measured" : "estimate"}</span>
        </span>
        <span className="context-ratio">
          {count(used)} <span>/ {count(limit)} tokens</span>
        </span>
        <span className="context-popover-track" aria-hidden="true">
          <span className="context-input" style={{ width: `${inputShare}%` }} />
          <span
            className="context-output"
            style={{ width: `${outputShare}%` }}
          />
        </span>
        <span className="context-row">
          <span>
            <i className="token-legend-input" />
            Latest input
          </span>
          <span>{count(measured ? input : null)}</span>
        </span>
        <span className="context-row">
          <span>
            <i className="token-legend-output" />
            Latest output
          </span>
          <span>{count(measured ? output : null)}</span>
        </span>
        {snapshot && !cloud && (
          <span className="context-row"><span>Compaction threshold</span><span>{count(snapshot.threshold_tokens)}</span></span>
        )}
        <span className="context-session-label">
          Session usage · cumulative reported tokens
        </span>
        <span className="context-row">
          <span>Total input</span>
          <span>{count(session?.input_tokens)}</span>
        </span>
        <span className="context-row">
          <span>Total output</span>
          <span>{count(session?.output_tokens)}</span>
        </span>
        <span className="context-note">
          {paused ? "The estimated prompt and output reserve exceed the model context window."
            : preflight ? "Estimated from the serialized request."
            : limit ? "Latest usage is provider-reported. Capacity comes from model metadata."
            : "Model capacity is unavailable."}
        </span>
      </span>
    </span>
  );
}
