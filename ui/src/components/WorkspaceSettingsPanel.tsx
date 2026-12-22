import { useEffect, useState } from "react";
import { getWorkspaceSettings, registerWorkspace, saveWorkspaceSettings } from "../api/client";
import type { WorkspaceSettings } from "../api/types";
import { BUILTIN_TOOL_NAMES } from "../config";

type ApprovalMode = WorkspaceSettings["tool_approval"]["mode"];

function toggleTool(names: string[], name: string) {
  return names.includes(name) ? names.filter(tool => tool !== name) : [...names, name];
}

function sameTools(a: string[], b: string[]) {
  return a.length === b.length && a.every(name => b.includes(name));
}

export function WorkspaceSettingsPanel({ workspacePath, workspaceId, onRegister }: {
  workspacePath: string;
  workspaceId?: string;
  onRegister: (path: string, id: string) => void;
}) {
  const [saved, setSaved] = useState<WorkspaceSettings | null>(null);
  const [steps, setSteps] = useState("");
  const [seconds, setSeconds] = useState("");
  const [mode, setMode] = useState<ApprovalMode>("never");
  const [approvalTools, setApprovalTools] = useState<string[]>([]);
  const [disabledTools, setDisabledTools] = useState<string[]>([]);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [saving, setSaving] = useState(false);
  const [attempt, setAttempt] = useState(0);

  function loadFields(settings: WorkspaceSettings) {
    setSteps(String(settings.agent.max_steps));
    setSeconds(String(settings.agent.max_run_seconds));
    setMode(settings.tool_approval.mode);
    setApprovalTools(settings.tool_approval.tools);
    setDisabledTools(settings.disabled_tools);
  }

  useEffect(() => {
    const controller = new AbortController();
    void (async () => {
      try {
        if (!workspaceId) {
          // Chats saved before registration was introduced have only a path.
          const registered = await registerWorkspace(workspacePath, controller.signal);
          if (!controller.signal.aborted) onRegister(workspacePath, registered.id);
          return;
        }
        const settings = await getWorkspaceSettings(workspaceId, controller.signal);
        if (controller.signal.aborted) return;
        loadFields(settings);
        setSaved(settings);
      } catch (cause) {
        if (!controller.signal.aborted) setError(cause instanceof Error ? cause.message : String(cause));
      }
    })();
    return () => controller.abort();
  }, [workspacePath, workspaceId, onRegister, attempt]);

  const stepValue = Number(steps);
  const secondValue = Number(seconds);
  const valid = Number.isSafeInteger(stepValue) && stepValue > 0
    && Number.isFinite(secondValue) && secondValue > 0;
  const selectedTools = mode === "selected" ? approvalTools : [];
  const dirty = saved && (stepValue !== saved.agent.max_steps || secondValue !== saved.agent.max_run_seconds
    || mode !== saved.tool_approval.mode || !sameTools(selectedTools, saved.tool_approval.tools)
    || !sameTools(disabledTools, saved.disabled_tools));
  const tools = [...new Set([
    ...BUILTIN_TOOL_NAMES, ...(saved?.disabled_tools ?? []), ...(saved?.tool_approval.tools ?? []),
  ])].sort();

  async function save(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!workspaceId || !valid || !dirty || saving) return;
    setSaving(true);
    setError("");
    setNotice("");
    try {
      const result = await saveWorkspaceSettings(workspaceId, {
        disabled_tools: disabledTools,
        tool_approval: { mode, tools: selectedTools },
        agent: { max_steps: stepValue, max_run_seconds: secondValue },
      });
      setSaved(result);
      loadFields(result);
      setNotice("Saved. Changes apply to new runs in this workspace.");
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : String(cause));
    } finally {
      setSaving(false);
    }
  }

  return (
    <section className="preferences-section">
      <h3>Workspace settings</h3>
      <p className="workspace-settings-path">{workspacePath}</p>
      {!saved ? (
        error ? <div className="workspace-settings-load-error">
          <p role="alert" className="field-error">{error}</p>
          <button type="button" className="secondary-button" onClick={() => { setError(""); setAttempt(n => n + 1); }}>Retry</button>
        </div> : <p role="status">Loading workspace settings…</p>
      ) : (
        <form className="preference-group workspace-settings-form" onSubmit={save} onChange={() => setNotice("")}>
          <label className="preference-row">
            <span className="access-copy"><strong>Maximum steps</strong><small>Maximum model calls per turn.</small></span>
            <input type="number" min="1" step="1" required value={steps} disabled={saving}
              onChange={event => setSteps(event.target.value)} />
          </label>
          <label className="preference-row">
            <span className="access-copy"><strong>Maximum run time</strong><small>Overall deadline in seconds.</small></span>
            <input type="number" min="0" step="any" required value={seconds} disabled={saving}
              onChange={event => setSeconds(event.target.value)} />
          </label>
          <label className="preference-row">
            <span className="access-copy"><strong>Tool approval</strong><small>Choose when the agent must ask before using a tool.</small></span>
            <select value={mode} disabled={saving} onChange={event => setMode(event.target.value as ApprovalMode)}>
              <option value="never">Never ask</option>
              <option value="always">Ask for all tools</option>
              <option value="selected">Ask for selected tools</option>
            </select>
          </label>
          <fieldset className="workspace-tool-policy" disabled={saving}>
            <legend>Tool permissions</legend>
            <p>Disabled tools cannot run. Availability also depends on the workspace and backend.</p>
            <table>
              <thead><tr><th scope="col">Tool</th><th scope="col">Disable</th>{mode === "selected" && <th scope="col">Ask first</th>}</tr></thead>
              <tbody>{tools.map(name => {
                const builtIn = BUILTIN_TOOL_NAMES.includes(name);
                return <tr key={name}>
                  <th scope="row"><code>{name}</code></th>
                  <td><input type="checkbox" aria-label={`Disable ${name}`} checked={disabledTools.includes(name)}
                    disabled={!builtIn && !saved.disabled_tools.includes(name)}
                    onChange={() => setDisabledTools(current => toggleTool(current, name))} /></td>
                  {mode === "selected" && <td><input type="checkbox" aria-label={`Ask before ${name}`} checked={approvalTools.includes(name)}
                    disabled={!builtIn && !saved.tool_approval.tools.includes(name)}
                    onChange={() => setApprovalTools(current => toggleTool(current, name))} /></td>}
                </tr>;
              })}</tbody>
            </table>
          </fieldset>
          <div className="workspace-settings-footer">
            <span role={error ? "alert" : "status"} className={error ? "field-error" : ""}>
              {error || notice || (!valid ? "Enter positive limits and a whole number of steps." : "")}
            </span>
            <button className="primary-button" type="submit" disabled={!valid || !dirty || saving}>
              {saving ? "Saving…" : "Save workspace settings"}
            </button>
          </div>
        </form>
      )}
    </section>
  );
}
