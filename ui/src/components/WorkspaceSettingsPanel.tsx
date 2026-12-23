import { useEffect, useState } from "react";
import { getWorkspaceSettings, registerWorkspace, saveWorkspaceSettings, getSessionSettings, saveSessionSettings } from "../api/client";
import type { WorkspaceSettings, SessionSettings } from "../api/types";
import { BUILTIN_TOOL_NAMES } from "../config";

type ApprovalMode = WorkspaceSettings["tool_approval"]["mode"];

function toggleTool(names: string[], name: string) {
  return names.includes(name) ? names.filter(tool => tool !== name) : [...names, name];
}

function sameTools(a: string[], b: string[]) {
  return a.length === b.length && a.every(name => b.includes(name));
}

export function WorkspaceSettingsPanel({ workspacePath, workspaceId, onRegister, sessionId, running = false }: {
  workspacePath: string;
  sessionId?: string;
  running?: boolean;
  workspaceId?: string;
  onRegister: (path: string, id: string) => void;
}) {
  const [defaults, setDefaults] = useState<WorkspaceSettings | null>(null);
  const [overrides, setOverrides] = useState<SessionSettings>({});
  const [overrideKeys, setOverrideKeys] = useState<string[]>([]);
  const [savedKeys, setSavedKeys] = useState<string[]>([]);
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
        setDefaults(settings);
        if (sessionId) {
          const result = await getSessionSettings(sessionId);
          if (controller.signal.aborted) return;
          setOverrides(result.overrides);
          const keys = [
            ...Object.keys(result.overrides.agent ?? {}),
            ...["disabled_tools", "tool_approval"].filter(key => key in result.overrides),
          ];
          setOverrideKeys(keys);
          setSavedKeys(keys);
          loadFields(result.effective);
          setSaved(result.effective);
        } else {
          loadFields(settings);
          setSaved(settings);
        }
      } catch (cause) {
        if (!controller.signal.aborted) setError(cause instanceof Error ? cause.message : String(cause));
      }
    })();
    return () => controller.abort();
  }, [workspacePath, workspaceId, onRegister, attempt, sessionId]);

  const stepValue = Number(steps);
  const secondValue = Number(seconds);
  const valid = Number.isSafeInteger(stepValue) && stepValue > 0
    && Number.isFinite(secondValue) && secondValue > 0;
  const selectedTools = mode === "selected" ? approvalTools : [];
  const dirty = saved && (!sameTools(overrideKeys, savedKeys) || stepValue !== saved.agent.max_steps || secondValue !== saved.agent.max_run_seconds
    || mode !== saved.tool_approval.mode || !sameTools(selectedTools, saved.tool_approval.tools)
    || !sameTools(disabledTools, saved.disabled_tools));
  const tools = [...new Set([
    ...BUILTIN_TOOL_NAMES, ...(saved?.disabled_tools ?? []), ...(saved?.tool_approval.tools ?? []),
  ])].sort();

  function inheritance(key: string) {
    if (!sessionId) return null;
    return <label className="workspace-inheritance">
      <input type="checkbox" aria-label={`Override ${key}`} checked={overrideKeys.includes(key)} disabled={saving || running}
        onChange={() => {
          setOverrideKeys(current => toggleTool(current, key));
          setNotice("");
          if (overrideKeys.includes(key) && defaults) {
            if (key === "max_steps") setSteps(String(defaults.agent.max_steps));
            if (key === "max_run_seconds") setSeconds(String(defaults.agent.max_run_seconds));
            if (key === "disabled_tools") setDisabledTools(defaults.disabled_tools);
            if (key === "tool_approval") { setMode(defaults.tool_approval.mode); setApprovalTools(defaults.tool_approval.tools); }
          }
        }} />Override workspace {overrideKeys.includes(key) ? "· Session value" : "· Inherited"}
    </label>;
  }
  const locked = (key: string) => saving || running || Boolean(sessionId && !overrideKeys.includes(key));

  async function save(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!workspaceId || !valid || !dirty || saving || running) return;
    setSaving(true);
    setError("");
    setNotice("");
    try {
      const values: WorkspaceSettings = {
        disabled_tools: disabledTools,
        tool_approval: { mode, tools: selectedTools },
        agent: { max_steps: stepValue, max_run_seconds: secondValue },
      };
      let result = values;
      if (sessionId) {
        const next: SessionSettings = { ...overrides };
        delete next.agent;
        delete next.disabled_tools;
        delete next.tool_approval;
        const agent: Partial<WorkspaceSettings["agent"]> = {};
        for (const key of ["max_steps", "max_run_seconds"] as const) {
          if (overrideKeys.includes(key)) agent[key] = values.agent[key];
        }
        if (Object.keys(agent).length) next.agent = agent;
        if (overrideKeys.includes("disabled_tools")) next.disabled_tools = disabledTools;
        if (overrideKeys.includes("tool_approval")) next.tool_approval = values.tool_approval;
        const stored = await saveSessionSettings(sessionId, next);
        setOverrides(stored);
        setSavedKeys([...overrideKeys]);
      } else {
        result = await saveWorkspaceSettings(workspaceId!, values);
      }
      setSaved(result);
      loadFields(result);
      setNotice(sessionId ? "Saved. Overrides apply to the next run in this session." : "Saved. Changes apply to new runs in this workspace.");
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : String(cause));
    } finally {
      setSaving(false);
    }
  }

  return (
    <section className="workspace-settings-content">
      {sessionId && <p className="workspace-override-notice">Session settings override workspace settings. Unchecked fields inherit workspace values. Uncheck an override and save to restore inheritance.</p>}
      {running && <p role="status" className="workspace-override-notice">Wait for the current run to finish before saving session settings.</p>}
      {!saved ? (
        error ? <div className="workspace-settings-load-error">
          <p role="alert" className="field-error">{error}</p>
          <button type="button" className="secondary-button" onClick={() => { setError(""); setAttempt(n => n + 1); }}>Retry</button>
        </div> : <p role="status">Loading workspace settings…</p>
      ) : (
        <form className="workspace-settings-form" onSubmit={save} onChange={() => setNotice("")}>
          <section className="workspace-settings-card" aria-labelledby="run-limits-heading">
            <div className="workspace-section-heading">
              <h3 id="run-limits-heading">Run limits</h3>
              <p>Set a budget for each turn {sessionId ? "in this session" : "in this workspace"}.</p>
            </div>
            <div className="workspace-limits-grid">
              <div className="workspace-limit-field">
                <label htmlFor="settings-max-steps">Maximum steps</label>
                <div className="workspace-limit-input">
                  <input type="text" id="settings-max-steps" aria-label="Maximum steps" inputMode="numeric" required aria-invalid={!Number.isSafeInteger(stepValue) || stepValue <= 0}
                    value={steps} disabled={locked("max_steps")} onChange={event => setSteps(event.target.value)} />
                  <span>steps</span>
                </div>
                <small>Model calls per turn</small>
                {inheritance("max_steps")}
              </div>
              <div className="workspace-limit-field">
                <label htmlFor="settings-max-seconds">Maximum run time</label>
                <div className="workspace-limit-input">
                  <input type="text" id="settings-max-seconds" aria-label="Maximum run time" inputMode="decimal" required aria-invalid={!Number.isFinite(secondValue) || secondValue <= 0}
                    value={seconds} disabled={locked("max_run_seconds")} onChange={event => setSeconds(event.target.value)} />
                  <span>seconds</span>
                </div>
                <small>Overall deadline per turn</small>
                {inheritance("max_run_seconds")}
              </div>
            </div>
          </section>
          <fieldset className="workspace-settings-card workspace-approval-policy" disabled={saving}>
            <legend>Tool approval</legend>
            <p>Choose when the agent asks for permission.</p>
            {inheritance("tool_approval")}
            <div className="workspace-approval-options">
              {([
                ["never", "Never ask", "Run enabled tools directly."],
                ["selected", "Selected tools", "Choose which tools need approval below."],
                ["always", "Always ask", "Approve every tool call before it runs."],
              ] as const).map(([value, title, description]) => (
                <label key={value} className="workspace-approval-option" data-selected={mode === value}>
                  <input type="radio" name="workspace-approval" disabled={locked("tool_approval")} value={value} checked={mode === value}
                    onChange={() => setMode(value)} />
                  <span><strong>{title}</strong><small>{description}</small></span>
                </label>
              ))}
            </div>
          </fieldset>
          <section className="workspace-settings-card" aria-labelledby="tool-permissions-heading">
            <div className="workspace-section-heading workspace-tool-heading">
              <div><h3 id="tool-permissions-heading">Tool permissions</h3><p>Control which tools the agent can use.</p></div>
              <span className="workspace-tool-count">{tools.filter(name => !disabledTools.includes(name)).length} / {tools.length} enabled</span>
            </div>
            {inheritance("disabled_tools")}
            <div className="workspace-permission-list">
              {tools.map(name => {
                const builtIn = BUILTIN_TOOL_NAMES.includes(name);
                const disabled = disabledTools.includes(name);
                return <div className="workspace-permission-row" key={name}>
                  <div className="workspace-tool-name"><code>{name}</code>
                    <small>{disabled ? "Disabled" : mode === "always" || (mode === "selected" && approvalTools.includes(name)) ? "Approval required" : "Runs without approval"}</small>
                  </div>
                  <div className="workspace-tool-controls">
                    {mode === "selected" && <label className="workspace-ask-control">
                      <input type="checkbox" aria-label={`Ask before ${name}`} checked={approvalTools.includes(name)}
                        disabled={locked("tool_approval") || disabled || (!builtIn && !saved.tool_approval.tools.includes(name))}
                        onChange={() => setApprovalTools(current => toggleTool(current, name))} />
                      Ask first
                    </label>}
                    <label className="workspace-toggle">
                      <input type="checkbox" role="switch" aria-label={`Enable ${name}`} checked={!disabled}
                        disabled={locked("disabled_tools") || (!builtIn && !saved.disabled_tools.includes(name))}
                        onChange={() => setDisabledTools(current => toggleTool(current, name))} />
                      <span aria-hidden="true" />
                    </label>
                  </div>
                </div>;
              })}
            </div>
            <p className="workspace-permissions-note">Tool availability also depends on the workspace and connected services.</p>
          </section>
          <div className="workspace-settings-footer">
            <span role={error ? "alert" : "status"} className={error ? "field-error" : ""}>
              {error || notice || (!valid ? "Enter positive limits and a whole number of steps." : dirty ? "You have unsaved changes." : sessionId ? "Overrides apply only to this session." : "Changes apply to new runs in this workspace.")}
            </span>
            <button type="button" className="secondary-button" disabled={!dirty || saving} onClick={() => { loadFields(saved); setOverrideKeys([...savedKeys]); setError(""); setNotice(""); }}>Reset</button>
            <button className="primary-button" type="submit" disabled={!valid || !dirty || saving || running}>
              {saving ? "Saving…" : "Save changes"}
            </button>
          </div>
        </form>
      )}
    </section>
  );
}
