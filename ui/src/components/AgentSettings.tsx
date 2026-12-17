import { useEffect, useState } from "react";
import { getHarnessSettings, saveHarnessSettings, type HarnessSettings } from "../api/client";

export function AgentSettings() {
  const [saved, setSaved] = useState<HarnessSettings | null>(null);
  const [steps, setSteps] = useState("");
  const [seconds, setSeconds] = useState("");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [saving, setSaving] = useState(false);
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    const controller = new AbortController();
    void getHarnessSettings(controller.signal).then(settings => {
      if (controller.signal.aborted) return;
      setSaved(settings);
      setSteps(String(settings.agent.max_steps));
      setSeconds(String(settings.agent.max_run_seconds));
    }).catch((cause: unknown) => {
      if (!controller.signal.aborted) setError(cause instanceof Error ? cause.message : String(cause));
    });
    return () => controller.abort();
  }, [attempt]);

  const stepValue = Number(steps);
  const secondValue = Number(seconds);
  const valid = steps.trim() !== "" && Number.isSafeInteger(stepValue) && stepValue > 0
    && seconds.trim() !== "" && Number.isFinite(secondValue) && secondValue > 0;
  const dirty = saved !== null && (stepValue !== saved.agent.max_steps || secondValue !== saved.agent.max_run_seconds);

  async function save(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!valid || !dirty || saving) return;
    setSaving(true);
    setError("");
    setNotice("");
    try {
      const result = await saveHarnessSettings({ agent: { max_steps: stepValue, max_run_seconds: secondValue } });
      setSaved(result);
      setSteps(String(result.agent.max_steps));
      setSeconds(String(result.agent.max_run_seconds));
      setNotice("Saved. Limits apply to the next turn.");
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : String(cause));
    } finally {
      setSaving(false);
    }
  }

  return (
    <section className="preferences-section">
      <h3>Run limits</h3>
      <p>Control how long each agent turn can run across workspaces.</p>
      {!saved ? (
        error ? <div role="alert" className="field-error">{error}{" "}
          <button type="button" className="secondary-button" onClick={() => { setError(""); setAttempt(n => n + 1); }}>Retry</button>
        </div> : <p role="status">Loading run limits…</p>
      ) : (
        <form className="preference-group agent-limits" onSubmit={save}>
          <label className="preference-row">
            <span className="access-copy"><strong>Maximum steps</strong><small>Maximum model calls per turn.</small></span>
            <input type="number" min="1" step="1" required value={steps} disabled={saving}
              onChange={event => { setSteps(event.target.value); setNotice(""); }} />
          </label>
          <label className="preference-row">
            <span className="access-copy"><strong>Maximum run time</strong><small>Overall deadline in seconds.</small></span>
            <input type="number" min="0" step="any" required value={seconds} disabled={saving}
              onChange={event => { setSeconds(event.target.value); setNotice(""); }} />
          </label>
          <div className="agent-limits-footer">
            <span role={error ? "alert" : "status"} className={error ? "field-error" : ""}>
              {error || notice || (!valid ? "Enter positive limits and a whole number of steps." : "")}
            </span>
            <button className="primary-button" type="submit" disabled={!valid || !dirty || saving}>
              {saving ? "Saving…" : "Save limits"}
            </button>
          </div>
        </form>
      )}
    </section>
  );
}
