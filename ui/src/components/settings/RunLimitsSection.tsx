import type { ReactNode } from "react";
import "./RunLimitsSection.css";

export interface RunLimitsSectionProps {
  sessionId?: string;
  steps: string;
  seconds: string;
  stepsValid: boolean;
  secondsValid: boolean;
  stepsDisabled: boolean;
  secondsDisabled: boolean;
  inheritance: (key: string) => ReactNode;
  onStepsChange: (value: string) => void;
  onSecondsChange: (value: string) => void;
}

interface LimitPreset {
  id: string;
  label: string;
  steps: string;
  seconds: string;
  summary: string;
}

const RUN_LIMIT_PRESETS: readonly LimitPreset[] = [
  { id: "quick", label: "Quick", steps: "12", seconds: "120", summary: "12 steps · 2m" },
  { id: "balanced", label: "Balanced", steps: "25", seconds: "300", summary: "25 steps · 5m" },
  { id: "deep", label: "Deep", steps: "60", seconds: "900", summary: "60 steps · 15m" },
];

function formatDurationHint(rawSeconds: string, valid: boolean): string | null {
  if (!valid) return null;
  const value = Number(rawSeconds);
  if (!Number.isFinite(value) || value < 60) return null;
  const totalSeconds = Math.round(value);
  const hours = Math.floor(totalSeconds / 3600);
  const minutes = Math.floor((totalSeconds % 3600) / 60);
  const remainder = totalSeconds % 60;
  if (hours > 0) {
    return minutes > 0 ? `${hours}h ${minutes}m` : `${hours}h`;
  }
  return remainder > 0 ? `${minutes}m ${remainder}s` : `${minutes}m`;
}

export function RunLimitsSection({
  sessionId,
  steps,
  seconds,
  stepsValid,
  secondsValid,
  stepsDisabled,
  secondsDisabled,
  inheritance,
  onStepsChange,
  onSecondsChange,
}: RunLimitsSectionProps) {
  const presetsDisabled = stepsDisabled || secondsDisabled;
  const currentStepsNum = stepsValid ? Number(steps) : NaN;
  const currentSecondsNum = secondsValid ? Number(seconds) : NaN;
  const durationHint = formatDurationHint(seconds, secondsValid);

  return (
    <section
      className="workspace-settings-section run-limits-section"
      aria-labelledby="run-limits-heading"
    >
      <div className="run-limits-header">
        <div className="run-limits-heading">
          <h3 id="run-limits-heading">Run limits</h3>
          <p>
            Per-turn execution budget for this {sessionId ? "session" : "workspace"}.
          </p>
        </div>

        <div className="run-limits-presets" role="group" aria-label="Run limit presets">
          {RUN_LIMIT_PRESETS.map(preset => {
            const isActive =
              currentStepsNum === Number(preset.steps) &&
              currentSecondsNum === Number(preset.seconds);
            return (
              <button
                key={preset.id}
                type="button"
                className="run-limits-preset"
                data-active={isActive || undefined}
                aria-pressed={isActive}
                disabled={presetsDisabled}
                title={preset.summary}
                onClick={() => {
                  onStepsChange(preset.steps);
                  onSecondsChange(preset.seconds);
                }}
              >
                {preset.label}
              </button>
            );
          })}
        </div>
      </div>

      <div className="run-limits-grid">
        <div
          className="run-limit-card"
          data-invalid={!stepsValid || undefined}
          data-disabled={stepsDisabled || undefined}
        >
          <div className="run-limit-card-top">
            <label htmlFor="settings-max-steps" className="run-limit-label">
              Maximum steps
            </label>
            {inheritance("max_steps")}
          </div>

          <div
            className="run-limit-input"
            data-invalid={!stepsValid || undefined}
            data-disabled={stepsDisabled || undefined}
          >
            <input
              type="text"
              id="settings-max-steps"
              aria-label="Maximum steps"
              inputMode="numeric"
              required
              aria-invalid={!stepsValid}
              value={steps}
              disabled={stepsDisabled}
              onChange={event => onStepsChange(event.target.value)}
            />
            <span className="run-limit-unit">steps</span>
          </div>

          <p className="run-limit-hint" data-tone={!stepsValid ? "error" : undefined}>
            {stepsValid
              ? "Max model calls allowed before stopping."
              : "Enter a positive whole number."}
          </p>
        </div>

        <div
          className="run-limit-card"
          data-invalid={!secondsValid || undefined}
          data-disabled={secondsDisabled || undefined}
        >
          <div className="run-limit-card-top">
            <label htmlFor="settings-max-seconds" className="run-limit-label">
              Maximum run time
            </label>
            {inheritance("max_run_seconds")}
          </div>

          <div
            className="run-limit-input"
            data-invalid={!secondsValid || undefined}
            data-disabled={secondsDisabled || undefined}
          >
            <input
              type="text"
              id="settings-max-seconds"
              aria-label="Maximum run time"
              inputMode="decimal"
              required
              aria-invalid={!secondsValid}
              value={seconds}
              disabled={secondsDisabled}
              onChange={event => onSecondsChange(event.target.value)}
            />
            <span className="run-limit-unit">
              {durationHint ? `sec · ${durationHint}` : "sec"}
            </span>
          </div>

          <p className="run-limit-hint" data-tone={!secondsValid ? "error" : undefined}>
            {secondsValid
              ? "Wall-clock deadline for a single turn."
              : "Enter a positive number of seconds."}
          </p>
        </div>
      </div>
    </section>
  );
}
