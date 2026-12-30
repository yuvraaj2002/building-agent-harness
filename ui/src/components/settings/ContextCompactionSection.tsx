import type { CSSProperties, ReactNode } from "react";
import { SlidersHorizontal } from "lucide-react";
import "./ContextCompactionSection.css";

export interface ContextCompactionSectionProps {
  sessionId?: string;
  compactionThreshold: string;
  tailPreservation: string;
  maxToolOutputChars: string;
  hotTailMessages: string;
  compactionValue: number;
  tailValue: number;
  savedCompaction: number;
  savedTail: number;
  compactionValid: boolean;
  tailValid: boolean;
  maxToolOutputValid: boolean;
  hotTailValid: boolean;
  visualThreshold: number;
  visualTail: number;
  tailStart: number;
  clampedTailWidth: number;
  locked: (key: string) => boolean;
  inheritance: (key: string) => ReactNode;
  onCompactionChange: (value: string) => void;
  onTailChange: (value: string) => void;
  onMaxToolOutputChange: (value: string) => void;
  onHotTailChange: (value: string) => void;
}

export function ContextCompactionSection({
  sessionId,
  compactionThreshold,
  tailPreservation,
  maxToolOutputChars,
  hotTailMessages,
  compactionValue,
  tailValue,
  savedCompaction,
  savedTail,
  compactionValid,
  tailValid,
  maxToolOutputValid,
  hotTailValid,
  visualThreshold,
  visualTail,
  tailStart,
  clampedTailWidth,
  locked,
  inheritance,
  onCompactionChange,
  onTailChange,
  onMaxToolOutputChange,
  onHotTailChange,
}: ContextCompactionSectionProps) {
  const compactionSliderValue = compactionValid ? compactionValue : savedCompaction;
  const tailSliderValue = tailValid ? tailValue : savedTail;
  const compactionFillPct = Math.max(0, Math.min(100, ((compactionSliderValue - 0.05) / (1 - 0.05)) * 100));
  const tailFillPct = Math.max(0, Math.min(100, (tailSliderValue / 0.95) * 100));

  return (
    <section
      className="workspace-settings-section ctx-section"
      aria-labelledby="context-compaction-heading"
    >
      <div className="workspace-section-header">
        <div className="workspace-section-title">
          <span className="workspace-section-icon" aria-hidden="true">
            <SlidersHorizontal size={15} />
          </span>
          <div>
            <h3 id="context-compaction-heading">Context &amp; compaction</h3>
            <p>
              Manage context window compaction and output pruning{" "}
              {sessionId ? "in this session" : "in this workspace"}.
            </p>
          </div>
        </div>
      </div>

      {/* Group 1: Automatic compaction */}
      <div className="ctx-group">
        <div className="ctx-group-heading">
          <span>Automatic compaction</span>
        </div>

        <div className="ctx-card">
          <div className="ctx-budget" aria-hidden="true">
            <div className="ctx-budget-legend">
              <span className="ctx-budget-stat">
                <i className="ctx-budget-swatch" data-kind="threshold" />
                Compacts at <strong>{visualThreshold}%</strong>
              </span>
              <span className="ctx-budget-stat">
                <i className="ctx-budget-swatch" data-kind="tail" />
                Keeps <strong>{visualTail}%</strong> recent tail
              </span>
            </div>
            <div className="ctx-budget-bar">
              <div
                className="ctx-budget-fill"
                style={{ width: `${visualThreshold}%` }}
              />
              <div
                className="ctx-budget-tail"
                style={{ left: `${tailStart}%`, width: `${clampedTailWidth}%` }}
              />
              <div
                className="ctx-budget-marker"
                style={{ left: `${visualThreshold}%` }}
              />
            </div>
          </div>

          <div className="ctx-row ctx-row-ratio">
            <div className="workspace-setting-meta">
              <div className="workspace-setting-label-row">
                <label htmlFor="settings-compaction-threshold">Compaction threshold</label>
                {inheritance("compaction_threshold_ratio")}
              </div>
              <p>Context share (0.01–1.0) that triggers automatic compaction.</p>
            </div>
            <div
              className="ctx-ratio-control"
              data-disabled={locked("compaction_threshold_ratio") || undefined}
            >
              <input
                type="range"
                className="ctx-range"
                aria-label="Compaction threshold slider"
                min={0.05}
                max={1}
                step={0.05}
                style={{ "--pct": `${compactionFillPct}%` } as CSSProperties}
                value={compactionSliderValue}
                disabled={locked("compaction_threshold_ratio")}
                onChange={event => onCompactionChange(event.target.value)}
              />
              <div
                className="ctx-ratio-input"
                data-invalid={!compactionValid || undefined}
                data-disabled={locked("compaction_threshold_ratio") || undefined}
              >
                <input
                  type="number"
                  id="settings-compaction-threshold"
                  aria-label="Compaction threshold ratio"
                  inputMode="decimal"
                  min={0}
                  max={1}
                  step={0.05}
                  required
                  aria-invalid={!compactionValid}
                  value={compactionThreshold}
                  disabled={locked("compaction_threshold_ratio")}
                  onChange={event => onCompactionChange(event.target.value)}
                />
              </div>
            </div>
          </div>

          <div className="ctx-row ctx-row-ratio">
            <div className="workspace-setting-meta">
              <div className="workspace-setting-label-row">
                <label htmlFor="settings-tail-preservation">Tail preservation</label>
                {inheritance("tail_preservation_ratio")}
              </div>
              <p>Recent context share (0–0.95) kept verbatim when compacting.</p>
            </div>
            <div
              className="ctx-ratio-control"
              data-disabled={locked("tail_preservation_ratio") || undefined}
            >
              <input
                type="range"
                className="ctx-range"
                aria-label="Tail preservation slider"
                min={0}
                max={0.95}
                step={0.05}
                style={{ "--pct": `${tailFillPct}%` } as CSSProperties}
                value={tailSliderValue}
                disabled={locked("tail_preservation_ratio")}
                onChange={event => onTailChange(event.target.value)}
              />
              <div
                className="ctx-ratio-input"
                data-invalid={!tailValid || undefined}
                data-disabled={locked("tail_preservation_ratio") || undefined}
              >
                <input
                  type="number"
                  id="settings-tail-preservation"
                  aria-label="Tail preservation ratio"
                  inputMode="decimal"
                  min={0}
                  max={0.95}
                  step={0.05}
                  required
                  aria-invalid={!tailValid}
                  value={tailPreservation}
                  disabled={locked("tail_preservation_ratio")}
                  onChange={event => onTailChange(event.target.value)}
                />
              </div>
            </div>
          </div>
        </div>
      </div>

      {/* Group 2: Pruning & output caps */}
      <div className="ctx-group ctx-group-quiet">
        <div className="ctx-group-heading">
          <span>Pruning &amp; output caps</span>
        </div>

        <div className="ctx-card ctx-card-quiet">
          <div className="ctx-row">
            <div className="workspace-setting-meta">
              <div className="workspace-setting-label-row">
                <label htmlFor="settings-max-tool-output">Tool output limit</label>
                {inheritance("max_tool_output_chars")}
              </div>
              <p>Cap large tool outputs and offload overflow to disk (min 256, default 12,000).</p>
            </div>
            <div className="workspace-setting-control">
              <div
                className="workspace-compact-input"
                data-invalid={!maxToolOutputValid || undefined}
                data-disabled={locked("max_tool_output_chars") || undefined}
              >
                <input
                  type="text"
                  id="settings-max-tool-output"
                  aria-label="Tool output limit"
                  inputMode="numeric"
                  required
                  aria-invalid={!maxToolOutputValid}
                  value={maxToolOutputChars}
                  disabled={locked("max_tool_output_chars")}
                  onChange={event => onMaxToolOutputChange(event.target.value)}
                />
                <span className="workspace-input-unit">chars</span>
              </div>
            </div>
          </div>

          <div className="ctx-row">
            <div className="workspace-setting-meta">
              <div className="workspace-setting-label-row">
                <label htmlFor="settings-hot-tail-messages">Hot tail messages</label>
                {inheritance("hot_tail_messages")}
              </div>
              <p>Recent messages kept intact before older tool outputs are pruned.</p>
            </div>
            <div className="workspace-setting-control">
              <div
                className="workspace-compact-input"
                data-invalid={!hotTailValid || undefined}
                data-disabled={locked("hot_tail_messages") || undefined}
              >
                <input
                  type="text"
                  id="settings-hot-tail-messages"
                  aria-label="Hot tail messages"
                  inputMode="numeric"
                  required
                  aria-invalid={!hotTailValid}
                  value={hotTailMessages}
                  disabled={locked("hot_tail_messages")}
                  onChange={event => onHotTailChange(event.target.value)}
                />
                <span className="workspace-input-unit">msgs</span>
              </div>
            </div>
          </div>
        </div>
      </div>
    </section>
  );
}
