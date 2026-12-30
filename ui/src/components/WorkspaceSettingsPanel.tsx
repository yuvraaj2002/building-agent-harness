import { useEffect, useState } from "react";
import {
  AlertCircle, Bot, Check, Gauge, Layers, ListChecks, Lock,
  RotateCcw, Search, ShieldCheck, SlidersHorizontal, Sparkles, Wrench, Zap,
} from "lucide-react";
import { ApiError, getWorkspaceSettings, registerWorkspace, saveWorkspaceSettings, getSessionSettings, saveSessionSettings, listSkills, type SkillSummary } from "../api/client";
import type { WorkspaceSettings, SessionSettings, SkillSource, DisabledSkillRef } from "../api/types";
import { BUILTIN_TOOL_NAMES } from "../config";

export type WorkspaceSettingsSection = "limits" | "context" | "tools" | "skills";

type ApprovalMode = WorkspaceSettings["tool_approval"]["mode"];

const SETTINGS_SECTIONS: ReadonlyArray<{
  id: WorkspaceSettingsSection;
  label: string;
  icon: typeof Gauge;
  keys: readonly string[];
}> = [
  { id: "limits", label: "Run Limits", icon: Gauge, keys: ["max_steps", "max_run_seconds"] },
  {
    id: "context",
    label: "Context & Compaction",
    icon: SlidersHorizontal,
    keys: ["compaction_threshold_ratio", "tail_preservation_ratio", "max_tool_output_chars", "hot_tail_messages"],
  },
  { id: "tools", label: "Tools & Approvals", icon: ShieldCheck, keys: ["tool_approval", "disabled_tools"] },
  { id: "skills", label: "Skills", icon: Sparkles, keys: ["skill_sources", "disabled_skills", "max_skill_description_chars", "max_skill_catalog_chars"] },
];

const DEFAULT_COMPACTION_THRESHOLD_RATIO = 0.8;
const DEFAULT_TAIL_PRESERVATION_RATIO = 0.2;
const DEFAULT_MAX_TOOL_OUTPUT_CHARS = 12000;
const MIN_TOOL_OUTPUT_CHARS = 256;
const DEFAULT_HOT_TAIL_MESSAGES = 8;
const DEFAULT_MAX_SKILL_DESCRIPTION_CHARS = 160;
const MIN_SKILL_DESCRIPTION_CHARS = 40;
const DEFAULT_MAX_SKILL_CATALOG_CHARS = 4000;
const MIN_SKILL_CATALOG_CHARS = 200;
const DEFAULT_SKILL_SOURCES: SkillSource[] = ["agents", "claude", "codex"];
const SKILL_SOURCE_OPTIONS: ReadonlyArray<{ id: SkillSource; label: string; dir: string }> = [
  { id: "agents", label: "Agents", dir: ".agents" },
  { id: "claude", label: "Claude", dir: ".claude" },
  { id: "codex", label: "Codex", dir: ".codex" },
];

function normalizeSkillSources(sources: readonly SkillSource[] | undefined | null): SkillSource[] {
  if (!sources) return [...DEFAULT_SKILL_SOURCES];
  const selected = new Set(sources);
  return DEFAULT_SKILL_SOURCES.filter(source => selected.has(source));
}

function skillRefKey(ref: Pick<DisabledSkillRef, "name" | "scope" | "source">): string {
  return `${ref.name}\0${ref.scope}\0${ref.source}`;
}

function normalizeDisabledSkills(refs: readonly DisabledSkillRef[] | undefined | null): DisabledSkillRef[] {
  if (!refs) return [];
  const seen = new Set<string>();
  const result: DisabledSkillRef[] = [];
  for (const ref of refs) {
    const key = skillRefKey(ref);
    if (seen.has(key)) continue;
    seen.add(key);
    result.push({ name: ref.name, scope: ref.scope, source: ref.source });
  }
  result.sort((a, b) =>
    a.name.localeCompare(b.name)
    || a.scope.localeCompare(b.scope)
    || a.source.localeCompare(b.source),
  );
  return result;
}

function sameSkillRefs(a: readonly DisabledSkillRef[], b: readonly DisabledSkillRef[]): boolean {
  return a.length === b.length && a.every((ref, index) => {
    const other = b[index];
    return other !== undefined
      && ref.name === other.name
      && ref.scope === other.scope
      && ref.source === other.source;
  });
}

function toggleDisabledSkill(refs: readonly DisabledSkillRef[], target: DisabledSkillRef): DisabledSkillRef[] {
  const key = skillRefKey(target);
  const exists = refs.some(ref => skillRefKey(ref) === key);
  return normalizeDisabledSkills(
    exists
      ? refs.filter(ref => skillRefKey(ref) !== key)
      : [...refs, target],
  );
}

function toggleTool(names: string[], name: string) {
  return names.includes(name) ? names.filter(tool => tool !== name) : [...names, name];
}

function sameTools(a: string[], b: string[]) {
  return a.length === b.length && a.every(name => b.includes(name));
}

export function WorkspaceSettingsPanel({
  workspacePath,
  workspaceId,
  onRegister,
  sessionId,
  running = false,
  section,
  initialSection = "limits",
}: {
  workspacePath: string;
  sessionId?: string;
  running?: boolean;
  workspaceId?: string;
  onRegister: (path: string, id: string) => void;
  section?: WorkspaceSettingsSection;
  initialSection?: WorkspaceSettingsSection;
}) {
  const [activeSection, setActiveSection] = useState<WorkspaceSettingsSection>(section ?? initialSection);
  const currentSection = section ?? activeSection;
  const [defaults, setDefaults] = useState<WorkspaceSettings | null>(null);
  const [overrides, setOverrides] = useState<SessionSettings>({});
  const [overrideKeys, setOverrideKeys] = useState<string[]>([]);
  const [savedKeys, setSavedKeys] = useState<string[]>([]);
  const [saved, setSaved] = useState<WorkspaceSettings | null>(null);
  const [steps, setSteps] = useState("");
  const [seconds, setSeconds] = useState("");
  const [compactionThreshold, setCompactionThreshold] = useState("");
  const [tailPreservation, setTailPreservation] = useState("");
  const [maxToolOutputChars, setMaxToolOutputChars] = useState("");
  const [hotTailMessages, setHotTailMessages] = useState("");
  const [mode, setMode] = useState<ApprovalMode>("never");
  const [approvalTools, setApprovalTools] = useState<string[]>([]);
  const [disabledTools, setDisabledTools] = useState<string[]>([]);
  const [skillSources, setSkillSources] = useState<SkillSource[]>(DEFAULT_SKILL_SOURCES);
  const [disabledSkills, setDisabledSkills] = useState<DisabledSkillRef[]>([]);
  const [maxSkillDescriptionChars, setMaxSkillDescriptionChars] = useState("");
  const [maxSkillCatalogChars, setMaxSkillCatalogChars] = useState("");
  const [skillCatalog, setSkillCatalog] = useState<SkillSummary[]>([]);
  const [skillCatalogError, setSkillCatalogError] = useState("");
  const [skillCatalogLoading, setSkillCatalogLoading] = useState(false);
  const [skillCatalogRefresh, setSkillCatalogRefresh] = useState(0);
  const [skillQuery, setSkillQuery] = useState("");
  const [toolQuery, setToolQuery] = useState("");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [saving, setSaving] = useState(false);
  const [attempt, setAttempt] = useState(0);

  function loadFields(settings: WorkspaceSettings) {
    setSteps(String(settings.agent.max_steps));
    setSeconds(String(settings.agent.max_run_seconds));
    setCompactionThreshold(String(settings.compaction_threshold_ratio ?? DEFAULT_COMPACTION_THRESHOLD_RATIO));
    setTailPreservation(String(settings.tail_preservation_ratio ?? DEFAULT_TAIL_PRESERVATION_RATIO));
    setMaxToolOutputChars(String(settings.max_tool_output_chars ?? DEFAULT_MAX_TOOL_OUTPUT_CHARS));
    setHotTailMessages(String(settings.hot_tail_messages ?? DEFAULT_HOT_TAIL_MESSAGES));
    setMode(settings.tool_approval.mode);
    setApprovalTools(settings.tool_approval.tools);
    setDisabledTools(settings.disabled_tools);
    setSkillSources(normalizeSkillSources(settings.skill_sources));
    setDisabledSkills(normalizeDisabledSkills(settings.disabled_skills));
    setMaxSkillDescriptionChars(String(settings.max_skill_description_chars ?? DEFAULT_MAX_SKILL_DESCRIPTION_CHARS));
    setMaxSkillCatalogChars(String(settings.max_skill_catalog_chars ?? DEFAULT_MAX_SKILL_CATALOG_CHARS));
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
        let settings: WorkspaceSettings;
        try {
          settings = await getWorkspaceSettings(workspaceId, controller.signal);
        } catch (err) {
          if (err instanceof ApiError && err.status === 404) {
            const registered = await registerWorkspace(workspacePath, controller.signal);
            if (!controller.signal.aborted) onRegister(workspacePath, registered.id);
            settings = registered.settings;
          } else {
            throw err;
          }
        }
        if (controller.signal.aborted) return;
        setDefaults(settings);
        if (sessionId) {
          const result = await getSessionSettings(sessionId);
          if (controller.signal.aborted) return;
          setOverrides(result.overrides);
          const keys = [
            ...Object.keys(result.overrides.agent ?? {}),
            ...(["disabled_tools", "tool_approval", "compaction_threshold_ratio", "tail_preservation_ratio", "max_tool_output_chars", "hot_tail_messages", "skill_sources", "disabled_skills", "max_skill_description_chars", "max_skill_catalog_chars"] as const)
              .filter(key => result.overrides[key] != null),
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

  useEffect(() => {
    if (!sessionId) {
      setSkillCatalog([]);
      setSkillCatalogError("");
      setSkillCatalogLoading(false);
      return;
    }
    const controller = new AbortController();
    setSkillCatalogLoading(true);
    setSkillCatalogError("");
    void (async () => {
      try {
        const items = await listSkills(sessionId, controller.signal, { includeDisabled: true });
        if (!controller.signal.aborted) {
          setSkillCatalog(items);
        }
      } catch (cause) {
        if (!controller.signal.aborted) {
          setSkillCatalog([]);
          setSkillCatalogError(cause instanceof Error ? cause.message : "Could not load discovered skills.");
        }
      } finally {
        if (!controller.signal.aborted) {
          setSkillCatalogLoading(false);
        }
      }
    })();
    return () => controller.abort();
  }, [sessionId, attempt, skillCatalogRefresh]);

  const stepValue = Number(steps);
  const secondValue = Number(seconds);
  const stepsValid = Number.isSafeInteger(stepValue) && stepValue > 0;
  const secondsValid = Number.isFinite(secondValue) && secondValue > 0;
  const compactionValue = compactionThreshold.trim() === "" ? NaN : Number(compactionThreshold);
  const tailValue = tailPreservation.trim() === "" ? NaN : Number(tailPreservation);
  const maxToolOutputValue = maxToolOutputChars.trim() === "" ? NaN : Number(maxToolOutputChars);
  const trimmedHotTail = hotTailMessages.trim();
  const hotTailValue = /^\d+$/.test(trimmedHotTail) ? Number(trimmedHotTail) : NaN;
  const compactionValid = Number.isFinite(compactionValue) && compactionValue > 0 && compactionValue <= 1;
  const tailValid = Number.isFinite(tailValue) && tailValue >= 0 && tailValue < 1;
  const maxToolOutputValid = Number.isSafeInteger(maxToolOutputValue) && maxToolOutputValue >= MIN_TOOL_OUTPUT_CHARS;
  const hotTailValid = Number.isSafeInteger(hotTailValue) && hotTailValue >= 0;
  const normalizedSkillSources = normalizeSkillSources(skillSources);
  const normalizedDisabledSkills = normalizeDisabledSkills(disabledSkills);
  const maxSkillDescriptionValue = maxSkillDescriptionChars.trim() === "" ? NaN : Number(maxSkillDescriptionChars);
  const maxSkillCatalogValue = maxSkillCatalogChars.trim() === "" ? NaN : Number(maxSkillCatalogChars);
  const maxSkillDescriptionValid = Number.isSafeInteger(maxSkillDescriptionValue) && maxSkillDescriptionValue >= MIN_SKILL_DESCRIPTION_CHARS;
  const maxSkillCatalogValid = Number.isSafeInteger(maxSkillCatalogValue) && maxSkillCatalogValue >= MIN_SKILL_CATALOG_CHARS;
  const skillSourcesValid = normalizedSkillSources.length > 0;
  const valid = stepsValid && secondsValid && compactionValid && tailValid && maxToolOutputValid && hotTailValid && skillSourcesValid && maxSkillDescriptionValid && maxSkillCatalogValid;
  const selectedTools = mode === "selected" ? approvalTools : [];
  const savedCompaction = saved?.compaction_threshold_ratio ?? DEFAULT_COMPACTION_THRESHOLD_RATIO;
  const savedTail = saved?.tail_preservation_ratio ?? DEFAULT_TAIL_PRESERVATION_RATIO;
  const savedMaxToolOutput = saved?.max_tool_output_chars ?? DEFAULT_MAX_TOOL_OUTPUT_CHARS;
  const savedHotTail = saved?.hot_tail_messages ?? DEFAULT_HOT_TAIL_MESSAGES;
  const savedMaxSkillDescription = saved?.max_skill_description_chars ?? DEFAULT_MAX_SKILL_DESCRIPTION_CHARS;
  const savedMaxSkillCatalog = saved?.max_skill_catalog_chars ?? DEFAULT_MAX_SKILL_CATALOG_CHARS;
  const savedSkillSources = normalizeSkillSources(saved?.skill_sources);
  const savedDisabledSkills = normalizeDisabledSkills(saved?.disabled_skills);
  const dirty = Boolean(saved && (!sameTools(overrideKeys, savedKeys)
    || stepValue !== saved.agent.max_steps
    || secondValue !== saved.agent.max_run_seconds
    || compactionValue !== savedCompaction
    || tailValue !== savedTail
    || maxToolOutputValue !== savedMaxToolOutput
    || hotTailValue !== savedHotTail
    || maxSkillDescriptionValue !== savedMaxSkillDescription
    || maxSkillCatalogValue !== savedMaxSkillCatalog
    || mode !== saved.tool_approval.mode
    || !sameTools(selectedTools, saved.tool_approval.tools)
    || !sameTools(disabledTools, saved.disabled_tools)
    || !sameTools(normalizedSkillSources, savedSkillSources)
    || !sameSkillRefs(normalizedDisabledSkills, savedDisabledSkills)));
  const disabledSkillKeySet = new Set(normalizedDisabledSkills.map(skillRefKey));
  const mergedSkillsMap = new Map<string, SkillSummary>();
  for (const skill of skillCatalog) {
    mergedSkillsMap.set(skillRefKey(skill), skill);
  }
  for (const ref of [...savedDisabledSkills, ...normalizedDisabledSkills]) {
    const key = skillRefKey(ref);
    if (!mergedSkillsMap.has(key)) {
      mergedSkillsMap.set(key, { name: ref.name, description: "", scope: ref.scope, source: ref.source, disabled: true });
    }
  }
  const mergedSkills = [...mergedSkillsMap.values()].sort((a, b) =>
    a.name.localeCompare(b.name)
    || a.scope.localeCompare(b.scope)
    || a.source.localeCompare(b.source),
  );
  const normalizedSkillQuery = skillQuery.trim().toLowerCase();
  const filteredSkills = normalizedSkillQuery
    ? mergedSkills.filter(skill =>
      skill.name.toLowerCase().includes(normalizedSkillQuery)
      || skill.description.toLowerCase().includes(normalizedSkillQuery)
      || skill.scope.toLowerCase().includes(normalizedSkillQuery)
      || skill.source.toLowerCase().includes(normalizedSkillQuery))
    : mergedSkills;
  const disabledSkillCount = normalizedDisabledSkills.length;
  const tools = [...new Set([
    ...BUILTIN_TOOL_NAMES, ...(saved?.disabled_tools ?? []), ...(saved?.tool_approval.tools ?? []),
  ])].sort();
  const normalizedQuery = toolQuery.trim().toLowerCase();
  const filteredTools = normalizedQuery
    ? tools.filter(name => name.toLowerCase().includes(normalizedQuery))
    : tools;
  const enabledCount = tools.filter(name => !disabledTools.includes(name)).length;

  const visualThreshold = compactionValid ? Math.round(compactionValue * 100) : Math.round(savedCompaction * 100);
  const visualTail = tailValid ? Math.round(tailValue * 100) : Math.round(savedTail * 100);
  const clampedTailWidth = Math.min(visualTail, visualThreshold);
  const tailStart = Math.max(0, visualThreshold - clampedTailWidth);

  function inheritance(key: string) {
    if (!sessionId) return null;
    const isOverridden = overrideKeys.includes(key);
    return (
      <label className="workspace-inheritance" data-overridden={isOverridden}>
        <input
          type="checkbox"
          aria-label={`Override ${key}`}
          checked={isOverridden}
          disabled={saving || running}
          onChange={() => {
            setOverrideKeys(current => toggleTool(current, key));
            setNotice("");
            if (isOverridden && defaults) {
              if (key === "max_steps") setSteps(String(defaults.agent.max_steps));
              if (key === "max_run_seconds") setSeconds(String(defaults.agent.max_run_seconds));
              if (key === "compaction_threshold_ratio") {
                setCompactionThreshold(String(defaults.compaction_threshold_ratio ?? DEFAULT_COMPACTION_THRESHOLD_RATIO));
              }
              if (key === "tail_preservation_ratio") {
                setTailPreservation(String(defaults.tail_preservation_ratio ?? DEFAULT_TAIL_PRESERVATION_RATIO));
              }
              if (key === "max_tool_output_chars") {
                setMaxToolOutputChars(String(defaults.max_tool_output_chars ?? DEFAULT_MAX_TOOL_OUTPUT_CHARS));
              }
              if (key === "hot_tail_messages") {
                setHotTailMessages(String(defaults.hot_tail_messages ?? DEFAULT_HOT_TAIL_MESSAGES));
              }
              if (key === "disabled_tools") setDisabledTools(defaults.disabled_tools);
              if (key === "skill_sources") setSkillSources(normalizeSkillSources(defaults.skill_sources));
              if (key === "disabled_skills") setDisabledSkills(normalizeDisabledSkills(defaults.disabled_skills));
              if (key === "max_skill_description_chars") {
                setMaxSkillDescriptionChars(String(defaults.max_skill_description_chars ?? DEFAULT_MAX_SKILL_DESCRIPTION_CHARS));
              }
              if (key === "max_skill_catalog_chars") {
                setMaxSkillCatalogChars(String(defaults.max_skill_catalog_chars ?? DEFAULT_MAX_SKILL_CATALOG_CHARS));
              }
              if (key === "tool_approval") {
                setMode(defaults.tool_approval.mode);
                setApprovalTools(defaults.tool_approval.tools);
              }
            }
          }}
        />
        <span>{isOverridden ? "Session override" : "Inherited"}</span>
      </label>
    );
  }

  const locked = (_key?: string) => saving || running;

  function markOverridden(key: string) {
    if (!sessionId) return;
    setOverrideKeys(current => (current.includes(key) ? current : [...current, key]));
    setNotice("");
  }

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
        compaction_threshold_ratio: compactionValue,
        tail_preservation_ratio: tailValue,
        max_tool_output_chars: maxToolOutputValue,
        hot_tail_messages: hotTailValue,
        skill_sources: normalizedSkillSources,
        disabled_skills: normalizedDisabledSkills,
        max_skill_description_chars: maxSkillDescriptionValue,
        max_skill_catalog_chars: maxSkillCatalogValue,
      };
      let result = values;
      if (sessionId) {
        const next: SessionSettings = { ...overrides };
        delete next.agent;
        delete next.disabled_tools;
        delete next.tool_approval;
        delete next.compaction_threshold_ratio;
        delete next.tail_preservation_ratio;
        delete next.max_tool_output_chars;
        delete next.hot_tail_messages;
        delete next.skill_sources;
        delete next.disabled_skills;
        delete next.max_skill_description_chars;
        delete next.max_skill_catalog_chars;
        const agent: Partial<WorkspaceSettings["agent"]> = {};
        for (const key of ["max_steps", "max_run_seconds"] as const) {
          if (overrideKeys.includes(key)) agent[key] = values.agent[key];
        }
        if (Object.keys(agent).length) next.agent = agent;
        if (overrideKeys.includes("disabled_tools")) next.disabled_tools = disabledTools;
        if (overrideKeys.includes("tool_approval")) next.tool_approval = values.tool_approval;
        if (overrideKeys.includes("compaction_threshold_ratio")) next.compaction_threshold_ratio = compactionValue;
        if (overrideKeys.includes("tail_preservation_ratio")) next.tail_preservation_ratio = tailValue;
        if (overrideKeys.includes("max_tool_output_chars")) next.max_tool_output_chars = maxToolOutputValue;
        if (overrideKeys.includes("hot_tail_messages")) next.hot_tail_messages = hotTailValue;
        if (overrideKeys.includes("skill_sources")) next.skill_sources = normalizedSkillSources;
        if (overrideKeys.includes("disabled_skills")) next.disabled_skills = normalizedDisabledSkills;
        if (overrideKeys.includes("max_skill_description_chars")) next.max_skill_description_chars = maxSkillDescriptionValue;
        if (overrideKeys.includes("max_skill_catalog_chars")) next.max_skill_catalog_chars = maxSkillCatalogValue;
        const stored = await saveSessionSettings(sessionId, next);
        setOverrides(stored);
        setSavedKeys([...overrideKeys]);
      } else {
        result = await saveWorkspaceSettings(workspaceId!, values);
      }
      setSaved(result);
      loadFields(result);
      if (sessionId) setSkillCatalogRefresh(n => n + 1);
      setNotice(sessionId ? "Saved. Overrides apply to the next run in this session." : "Saved. Changes apply to new runs in this workspace.");
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : String(cause));
    } finally {
      setSaving(false);
    }
  }

  const statusTone = error ? "error" : !valid ? "warning" : dirty ? "dirty" : notice ? "saved" : "idle";
  const statusText = error
    || notice
    || (!valid
      ? (!compactionValid
        ? "Compaction threshold ratio must be greater than 0 and at most 1."
        : !tailValid
          ? "Tail preservation ratio must be at least 0 and less than 1."
          : !maxToolOutputValid
            ? `Tool output limit must be a whole number of at least ${MIN_TOOL_OUTPUT_CHARS} characters.`
            : !hotTailValid
              ? "Hot tail messages must be a whole number of 0 or greater."
              : !skillSourcesValid
                ? "Select at least one skill source."
                : "Enter positive limits and a whole number of steps.")
      : dirty
        ? "You have unsaved changes."
        : sessionId
          ? "Overrides apply only to this session."
          : "Changes apply to new runs in this workspace.");

  if (!saved) {
    return (
      <section className="workspace-settings-content workspace-settings-state">
        {error ? (
          <div className="workspace-settings-load-error">
            <p role="alert" className="field-error">{error}</p>
            <button type="button" className="secondary-button" onClick={() => { setError(""); setAttempt(n => n + 1); }}>Retry</button>
          </div>
        ) : (
          <div className="workspace-settings-loading" role="status">
            <span className="workspace-loading-dot" aria-hidden="true" />
            Loading workspace settings…
          </div>
        )}
      </section>
    );
  }

  return (
    <section className="workspace-settings-content">
      <form className="workspace-settings-form" onSubmit={save} onChange={() => setNotice("")}>
        <div className="workspace-settings-body">
          {!section && (
            <nav className="workspace-settings-nav" aria-label="Settings sections">
              <div className="workspace-settings-tablist" role="tablist" aria-label="Settings sections">
                {SETTINGS_SECTIONS.map(({ id, label, icon: Icon, keys }) => {
                  const isActive = currentSection === id;
                  const hasOverride = Boolean(sessionId) && keys.some(key => overrideKeys.includes(key));
                  return (
                    <button
                      key={id}
                      type="button"
                      role="tab"
                      id={`workspace-tab-${id}`}
                      aria-selected={isActive}
                      aria-controls={`workspace-panel-${id}`}
                      className="workspace-settings-nav-item"
                      data-active={isActive || undefined}
                      onClick={() => setActiveSection(id)}
                    >
                      <Icon size={15} className="workspace-settings-nav-icon" aria-hidden="true" />
                      <span className="workspace-settings-nav-label">{label}</span>
                      {hasOverride && (
                        <span
                          className="workspace-settings-nav-dot"
                          aria-hidden="true"
                          title="Has session override"
                        />
                      )}
                    </button>
                  );
                })}
              </div>
            </nav>
          )}

          <div
            className="workspace-settings-scroll"
            role={section ? undefined : "tabpanel"}
            id={section ? undefined : `workspace-panel-${currentSection}`}
            aria-labelledby={section ? undefined : `workspace-tab-${currentSection}`}
          >
            {running && (
              <div role="status" className="workspace-banner" data-tone="warning">
                <AlertCircle size={15} aria-hidden="true" />
                <span>Wait for the current run to finish before saving session settings.</span>
              </div>
            )}
            {sessionId && (
              <div className="workspace-banner" data-tone="info">
                <Layers size={15} aria-hidden="true" />
                <span>Session settings override workspace defaults. Toggle any override off and save to restore inheritance.</span>
              </div>
            )}

            {/* Section 1: Run Limits */}
            {currentSection === "limits" && (
              <section className="workspace-settings-section" aria-labelledby="run-limits-heading">
            <div className="workspace-section-header">
              <div className="workspace-section-title">
                <span className="workspace-section-icon" aria-hidden="true"><Gauge size={15} /></span>
                <div>
                  <h3 id="run-limits-heading">Run limits</h3>
                  <p>Set execution budgets for each agent turn {sessionId ? "in this session" : "in this workspace"}.</p>
                </div>
              </div>
            </div>
            <div className="workspace-settings-card">
              <div className="workspace-setting-row">
                <div className="workspace-setting-meta">
                  <div className="workspace-setting-label-row">
                    <label htmlFor="settings-max-steps">Maximum steps</label>
                    {inheritance("max_steps")}
                  </div>
                  <p>Maximum model calls allowed per turn before stopping.</p>
                </div>
                <div className="workspace-setting-control">
                  <div className="workspace-compact-input" data-invalid={!stepsValid || undefined} data-disabled={locked("max_steps") || undefined}>
                    <input
                      type="text"
                      id="settings-max-steps"
                      aria-label="Maximum steps"
                      inputMode="numeric"
                      required
                      aria-invalid={!stepsValid}
                      value={steps}
                      disabled={locked("max_steps")}
                      onChange={event => {
                        markOverridden("max_steps");
                        setSteps(event.target.value);
                      }}
                    />
                    <span className="workspace-input-unit">steps</span>
                  </div>
                </div>
              </div>

              <div className="workspace-setting-row">
                <div className="workspace-setting-meta">
                  <div className="workspace-setting-label-row">
                    <label htmlFor="settings-max-seconds">Maximum run time</label>
                    {inheritance("max_run_seconds")}
                  </div>
                  <p>Overall wall-clock deadline for a single turn.</p>
                </div>
                <div className="workspace-setting-control">
                  <div className="workspace-compact-input" data-invalid={!secondsValid || undefined} data-disabled={locked("max_run_seconds") || undefined}>
                    <input
                      type="text"
                      id="settings-max-seconds"
                      aria-label="Maximum run time"
                      inputMode="decimal"
                      required
                      aria-invalid={!secondsValid}
                      value={seconds}
                      disabled={locked("max_run_seconds")}
                      onChange={event => {
                        markOverridden("max_run_seconds");
                        setSeconds(event.target.value);
                      }}
                    />
                    <span className="workspace-input-unit">sec</span>
                  </div>
                </div>
              </div>
            </div>
          </section>
            )}

          {/* Section 2: Context & Compaction */}
          {currentSection === "context" && (
          <section className="workspace-settings-section" aria-labelledby="context-compaction-heading">
            <div className="workspace-section-header">
              <div className="workspace-section-title">
                <span className="workspace-section-icon" aria-hidden="true"><SlidersHorizontal size={15} /></span>
                <div>
                  <h3 id="context-compaction-heading">Context &amp; compaction</h3>
                  <p>Control when and how conversation history is compacted {sessionId ? "in this session" : "in this workspace"}.</p>
                </div>
              </div>
            </div>
            <div className="workspace-settings-card">
              <div className="workspace-budget-preview" aria-hidden="true">
                <div className="workspace-budget-legend">
                  <span className="workspace-budget-legend-item">
                    <i className="workspace-budget-swatch" data-kind="threshold" />
                    Compacts at <strong>{visualThreshold}%</strong>
                  </span>
                  <span className="workspace-budget-legend-item">
                    <i className="workspace-budget-swatch" data-kind="tail" />
                    Keeps <strong>{visualTail}%</strong> recent tail
                  </span>
                </div>
                <div className="workspace-budget-bar">
                  <div className="workspace-budget-fill" style={{ width: `${visualThreshold}%` }} />
                  <div
                    className="workspace-budget-tail"
                    style={{ left: `${tailStart}%`, width: `${clampedTailWidth}%` }}
                  />
                  <div className="workspace-budget-marker" style={{ left: `${visualThreshold}%` }} />
                </div>
              </div>

              <div className="workspace-setting-row workspace-setting-row-ratio">
                <div className="workspace-setting-meta">
                  <div className="workspace-setting-label-row">
                    <label htmlFor="settings-compaction-threshold">Compaction threshold ratio</label>
                    {inheritance("compaction_threshold_ratio")}
                  </div>
                  <p>Context usage ratio (1%–100%) that triggers automatic compaction.</p>
                </div>
                <div className="workspace-ratio-control">
                  <input
                    type="range"
                    className="workspace-range"
                    aria-label="Compaction threshold slider"
                    min={0.05}
                    max={1}
                    step={0.05}
                    value={compactionValid ? compactionValue : savedCompaction}
                    disabled={locked("compaction_threshold_ratio")}
                    onChange={event => {
                      markOverridden("compaction_threshold_ratio");
                      setCompactionThreshold(event.target.value);
                      setNotice("");
                    }}
                  />
                  <div className="workspace-ratio-number" data-invalid={!compactionValid || undefined} data-disabled={locked("compaction_threshold_ratio") || undefined}>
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
                      onChange={event => {
                        markOverridden("compaction_threshold_ratio");
                        setCompactionThreshold(event.target.value);
                      }}
                    />
                  </div>
                  <span className="workspace-ratio-pill" data-invalid={!compactionValid || undefined}>
                    {compactionValid ? `${Math.round(compactionValue * 100)}%` : "—"}
                  </span>
                </div>
              </div>

              <div className="workspace-setting-row workspace-setting-row-ratio">
                <div className="workspace-setting-meta">
                  <div className="workspace-setting-label-row">
                    <label htmlFor="settings-tail-preservation">Tail preservation ratio</label>
                    {inheritance("tail_preservation_ratio")}
                  </div>
                  <p>Recent context ratio (0%–95%) kept verbatim when compacting.</p>
                </div>
                <div className="workspace-ratio-control">
                  <input
                    type="range"
                    className="workspace-range"
                    aria-label="Tail preservation slider"
                    min={0}
                    max={0.95}
                    step={0.05}
                    value={tailValid ? tailValue : savedTail}
                    disabled={locked("tail_preservation_ratio")}
                    onChange={event => {
                      markOverridden("tail_preservation_ratio");
                      setTailPreservation(event.target.value);
                      setNotice("");
                    }}
                  />
                  <div className="workspace-ratio-number" data-invalid={!tailValid || undefined} data-disabled={locked("tail_preservation_ratio") || undefined}>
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
                      onChange={event => {
                        markOverridden("tail_preservation_ratio");
                        setTailPreservation(event.target.value);
                      }}
                    />
                  </div>
                  <span className="workspace-ratio-pill" data-invalid={!tailValid || undefined}>
                    {tailValid ? `${Math.round(tailValue * 100)}%` : "—"}
                  </span>
                </div>
              </div>

              <div className="workspace-setting-row">
                <div className="workspace-setting-meta">
                  <div className="workspace-setting-label-row">
                    <label htmlFor="settings-max-tool-output">Tool output limit</label>
                    {inheritance("max_tool_output_chars")}
                  </div>
                  <p>Outputs above this threshold are head+tail capped and offloaded to disk (min 256, default 12,000).</p>
                </div>
                <div className="workspace-setting-control">
                  <div className="workspace-compact-input" data-invalid={!maxToolOutputValid || undefined} data-disabled={locked("max_tool_output_chars") || undefined}>
                    <input
                      type="text"
                      id="settings-max-tool-output"
                      aria-label="Tool output limit"
                      inputMode="numeric"
                      required
                      aria-invalid={!maxToolOutputValid}
                      value={maxToolOutputChars}
                      disabled={locked("max_tool_output_chars")}
                      onChange={event => {
                        markOverridden("max_tool_output_chars");
                        setMaxToolOutputChars(event.target.value);
                      }}
                    />
                    <span className="workspace-input-unit">chars</span>
                  </div>
                </div>
              </div>

              <div className="workspace-setting-row">
                <div className="workspace-setting-meta">
                  <div className="workspace-setting-label-row">
                    <label htmlFor="settings-hot-tail-messages">Hot tail messages</label>
                    {inheritance("hot_tail_messages")}
                  </div>
                  <p>Recent messages kept unmasked before older tool outputs are pruned</p>
                </div>
                <div className="workspace-setting-control">
                  <div className="workspace-compact-input" data-invalid={!hotTailValid || undefined} data-disabled={locked("hot_tail_messages") || undefined}>
                    <input
                      type="text"
                      id="settings-hot-tail-messages"
                      aria-label="Hot tail messages"
                      inputMode="numeric"
                      required
                      aria-invalid={!hotTailValid}
                      value={hotTailMessages}
                      disabled={locked("hot_tail_messages")}
                      onChange={event => {
                        markOverridden("hot_tail_messages");
                        setHotTailMessages(event.target.value);
                      }}
                    />
                    <span className="workspace-input-unit">msgs</span>
                  </div>
                </div>
              </div>
            </div>
          </section>
          )}

          {/* Section 3: Tool Approvals & Permissions */}
          {currentSection === "tools" && (
          <>
          <fieldset className="workspace-settings-section workspace-approval-policy" disabled={saving}>
            <div className="workspace-section-header">
              <div className="workspace-section-title">
                <span className="workspace-section-icon" aria-hidden="true"><ShieldCheck size={15} /></span>
                <div>
                  <legend>Tool approval</legend>
                  <p>Choose when the agent asks for permission before running a tool.</p>
                </div>
              </div>
              {inheritance("tool_approval")}
            </div>
            <div className="workspace-approval-options">
              {([
                ["never", "Never ask", "Run enabled tools directly.", Zap],
                ["selected", "Selected tools", "Require approval for chosen tools below.", ListChecks],
                ["always", "Always ask", "Approve every tool call before it runs.", Lock],
              ] as const).map(([value, title, description, Icon]) => (
                <label key={value} className="workspace-approval-option" data-selected={mode === value}>
                  <input
                    type="radio"
                    name="workspace-approval"
                    disabled={locked("tool_approval")}
                    value={value}
                    checked={mode === value}
                    onChange={() => {
                      markOverridden("tool_approval");
                      setMode(value);
                    }}
                  />
                  <div className="workspace-approval-option-top">
                    <span className="workspace-approval-icon" aria-hidden="true"><Icon size={14} /></span>
                    <strong>{title}</strong>
                    <span className="workspace-radio-dot" aria-hidden="true" />
                  </div>
                  <small>{description}</small>
                </label>
              ))}
            </div>
          </fieldset>

          {/* Section 4: Tool Permissions */}
          <section className="workspace-settings-section" aria-labelledby="tool-permissions-heading">
            <div className="workspace-section-header">
              <div className="workspace-section-title">
                <span className="workspace-section-icon" aria-hidden="true"><Wrench size={15} /></span>
                <div>
                  <h3 id="tool-permissions-heading">Tool permissions</h3>
                  <p>Control which tools the agent can invoke.</p>
                </div>
              </div>
              <div className="workspace-section-actions">
                {inheritance("disabled_tools")}
                <span className="workspace-tool-count">{enabledCount} / {tools.length} enabled</span>
              </div>
            </div>

            <div className="workspace-settings-card workspace-tools-card">
              <div className="workspace-tool-search">
                <Search size={14} aria-hidden="true" />
                <input
                  type="search"
                  aria-label="Filter tools"
                  placeholder="Filter tools…"
                  value={toolQuery}
                  onChange={event => setToolQuery(event.target.value)}
                />
              </div>

              <div className="workspace-permission-list">
                {filteredTools.length === 0 ? (
                  <p className="workspace-tool-empty">No tools match “{toolQuery}”.</p>
                ) : filteredTools.map(name => {
                  const builtIn = BUILTIN_TOOL_NAMES.includes(name);
                  const disabled = disabledTools.includes(name);
                  const requiresApproval = !disabled && (mode === "always" || (mode === "selected" && approvalTools.includes(name)));
                  const statusKind = disabled ? "disabled" : requiresApproval ? "approval" : "auto";
                  return (
                    <div className="workspace-permission-row" key={name} data-disabled={disabled || undefined}>
                      <div className="workspace-tool-name">
                        <code>{name}</code>
                        <span className="workspace-tool-status" data-kind={statusKind}>
                          {disabled ? "Disabled" : requiresApproval ? "Approval required" : "Auto-run"}
                        </span>
                      </div>
                      <div className="workspace-tool-controls">
                        {mode === "selected" && (
                          <label className="workspace-ask-control" data-checked={approvalTools.includes(name) || undefined}>
                            <input
                              type="checkbox"
                              aria-label={`Ask before ${name}`}
                              checked={approvalTools.includes(name)}
                              disabled={locked("tool_approval") || disabled || (!builtIn && !saved.tool_approval.tools.includes(name))}
                              onChange={() => {
                                markOverridden("tool_approval");
                                setApprovalTools(current => toggleTool(current, name));
                              }}
                            />
                            <span>Ask first</span>
                          </label>
                        )}
                        <label className="workspace-toggle">
                          <input
                            type="checkbox"
                            role="switch"
                            aria-label={`Enable ${name}`}
                            checked={!disabled}
                            disabled={locked("disabled_tools") || (!builtIn && !saved.disabled_tools.includes(name))}
                            onChange={() => {
                              markOverridden("disabled_tools");
                              setDisabledTools(current => toggleTool(current, name));
                            }}
                          />
                          <span aria-hidden="true" />
                        </label>
                      </div>
                    </div>
                  );
                })}
              </div>
            </div>
            <p className="workspace-permissions-note">Tool availability also depends on the workspace and connected services.</p>
          </section>
          </>
          )}

          {/* Section 4: Skill Discovery */}
          {currentSection === "skills" && (
          <>
          <section className="workspace-settings-section" aria-labelledby="skill-discovery-heading">
            <div className="workspace-section-header">
              <div className="workspace-section-title">
                <span className="workspace-section-icon" aria-hidden="true"><Sparkles size={15} /></span>
                <div>
                  <h3 id="skill-discovery-heading">Skill discovery</h3>
                  <p>Choose which skill directories are discovered {sessionId ? "in this session" : "in this workspace"}.</p>
                </div>
              </div>
              {inheritance("skill_sources")}
            </div>

            <div className="workspace-settings-card">
              <div className="workspace-permission-list">
                {SKILL_SOURCE_OPTIONS.map(({ id, label, dir }) => {
                  const checked = skillSources.includes(id);
                  return (
                    <div className="workspace-permission-row" key={id}>
                      <div className="workspace-tool-name">
                        {id === "agents" ? (
                          <Bot size={14} className="skill-source-logo" aria-hidden="true" />
                        ) : id === "claude" ? (
                          <img className="skill-source-logo" src="/providers/claude.svg" alt="" aria-hidden="true" />
                        ) : (
                          <span className="skill-source-logo skill-source-openai" aria-hidden="true" />
                        )}
                        <span>{label}</span>
                        <code>{dir}</code>
                      </div>
                      <div className="workspace-tool-controls">
                        <label className="workspace-ask-control" data-checked={checked || undefined}>
                          <input
                            type="checkbox"
                            aria-label={`${label} (${dir})`}
                            checked={checked}
                            disabled={locked("skill_sources")}
                            onChange={() => {
                              markOverridden("skill_sources");
                              setSkillSources(current =>
                                normalizeSkillSources(
                                  current.includes(id)
                                    ? current.filter(source => source !== id)
                                    : [...current, id],
                                ),
                              );
                            }}
                          />
                          <span>{checked ? "Enabled" : "Disabled"}</span>
                        </label>
                      </div>
                    </div>
                  );
                })}
              </div>
            </div>
            <p className="workspace-permissions-note">Precedence: Workspace before User · Agents → Claude → Codex</p>
          </section>

          <section className="workspace-settings-section" aria-labelledby="skill-catalog-budget-heading">
            <div className="workspace-section-header">
              <div className="workspace-section-title">
                <span className="workspace-section-icon" aria-hidden="true"><SlidersHorizontal size={15} /></span>
                <div>
                  <h3 id="skill-catalog-budget-heading">Catalog budget</h3>
                  <p>Cap the Level-1 skill catalog in the system prompt; overflow skills remain searchable via <code>search_skills</code>.</p>
                </div>
              </div>
            </div>

            <div className="workspace-settings-card">
              <div className="workspace-setting-row">
                <div className="workspace-setting-meta">
                  <div className="workspace-setting-label-row">
                    <label htmlFor="settings-max-skill-description">Skill description limit</label>
                    {inheritance("max_skill_description_chars")}
                  </div>
                  <p>Maximum characters per skill description in the prompt catalog (min 40, default 160).</p>
                </div>
                <div className="workspace-setting-control">
                  <div className="workspace-compact-input" data-invalid={!maxSkillDescriptionValid || undefined} data-disabled={locked("max_skill_description_chars") || undefined}>
                    <input
                      type="text"
                      id="settings-max-skill-description"
                      aria-label="Skill description limit"
                      inputMode="numeric"
                      required
                      aria-invalid={!maxSkillDescriptionValid}
                      value={maxSkillDescriptionChars}
                      disabled={locked("max_skill_description_chars")}
                      onChange={event => {
                        markOverridden("max_skill_description_chars");
                        setMaxSkillDescriptionChars(event.target.value);
                      }}
                    />
                    <span className="workspace-input-unit">chars</span>
                  </div>
                </div>
              </div>

              <div className="workspace-setting-row">
                <div className="workspace-setting-meta">
                  <div className="workspace-setting-label-row">
                    <label htmlFor="settings-max-skill-catalog">Skill catalog budget</label>
                    {inheritance("max_skill_catalog_chars")}
                  </div>
                  <p>Total character budget for &lt;available_skills&gt; before overflow skills move to search_skills (min 200, default 4,000).</p>
                </div>
                <div className="workspace-setting-control">
                  <div className="workspace-compact-input" data-invalid={!maxSkillCatalogValid || undefined} data-disabled={locked("max_skill_catalog_chars") || undefined}>
                    <input
                      type="text"
                      id="settings-max-skill-catalog"
                      aria-label="Skill catalog budget"
                      inputMode="numeric"
                      required
                      aria-invalid={!maxSkillCatalogValid}
                      value={maxSkillCatalogChars}
                      disabled={locked("max_skill_catalog_chars")}
                      onChange={event => {
                        markOverridden("max_skill_catalog_chars");
                        setMaxSkillCatalogChars(event.target.value);
                      }}
                    />
                    <span className="workspace-input-unit">chars</span>
                  </div>
                </div>
              </div>
            </div>
          </section>

          <section className="workspace-settings-section" aria-labelledby="individual-skills-heading">
            <div className="workspace-section-header">
              <div className="workspace-section-title">
                <span className="workspace-section-icon" aria-hidden="true"><Sparkles size={15} /></span>
                <div>
                  <h3 id="individual-skills-heading">Individual skills</h3>
                  <p>Disable specific skills without turning off an entire directory.</p>
                </div>
              </div>
              <div className="workspace-section-actions">
                {inheritance("disabled_skills")}
                <span className="workspace-tool-count">
                  {disabledSkillCount > 0 ? `${disabledSkillCount} disabled` : "All enabled"}
                </span>
              </div>
            </div>

            <div className="workspace-settings-card workspace-tools-card">
              {skillCatalogError && (
                <p role="alert" className="workspace-skill-error">
                  Could not load skills: {skillCatalogError}
                </p>
              )}
              {mergedSkills.length > 5 && (
                <div className="workspace-tool-search">
                  <Search size={14} aria-hidden="true" />
                  <input
                    type="search"
                    aria-label="Filter skills"
                    placeholder="Filter skills…"
                    value={skillQuery}
                    onChange={event => setSkillQuery(event.target.value)}
                  />
                </div>
              )}

              <div className="workspace-permission-list">
                {skillCatalogLoading && mergedSkills.length === 0 ? (
                  <p className="workspace-tool-empty">Loading discovered skills…</p>
                ) : mergedSkills.length === 0 ? (
                  <p className="workspace-tool-empty">
                    {sessionId ? "No skills discovered." : "Open a session to browse discovered skills."}
                  </p>
                ) : filteredSkills.length === 0 ? (
                  <p className="workspace-tool-empty">No skills match “{skillQuery}”.</p>
                ) : filteredSkills.map(skill => {
                  const key = skillRefKey(skill);
                  const isDisabled = disabledSkillKeySet.has(key);
                  const shadows = !isDisabled ? (skill.shadows ?? []) : [];
                  return (
                    <div className="workspace-permission-row" key={key} data-disabled={isDisabled || undefined}>
                      <div className="workspace-skill-meta">
                        <div className="workspace-tool-name">
                          <code>{skill.name}</code>
                          <span className="workspace-skill-badge" data-scope={skill.scope}>{skill.scope}</span>
                          <span className="workspace-skill-badge">{skill.source}</span>
                          {shadows.length > 0 && (
                            <span
                              className="workspace-skill-badge"
                              data-shadow="true"
                              title={`Overrides ${shadows.map(s => `${s.scope}/${s.source}`).join(", ")}`}
                            >
                              {shadows.length === 1
                                ? `Overrides ${shadows[0].scope}/${shadows[0].source}`
                                : `Shadows ${shadows.length}`}
                            </span>
                          )}
                          {isDisabled && (
                            <span className="workspace-tool-status" data-kind="disabled">Disabled</span>
                          )}
                        </div>
                        {skill.description && (
                          <p className="workspace-skill-desc" title={skill.description}>{skill.description}</p>
                        )}
                      </div>
                      <div className="workspace-tool-controls">
                        <label className="workspace-toggle">
                          <input
                            type="checkbox"
                            role="switch"
                            aria-label={`Enable skill ${skill.name} (${skill.scope}, ${skill.source})`}
                            checked={!isDisabled}
                            disabled={locked("disabled_skills")}
                            onChange={() => {
                              markOverridden("disabled_skills");
                              setDisabledSkills(current =>
                                toggleDisabledSkill(current, {
                                  name: skill.name,
                                  scope: skill.scope,
                                  source: skill.source,
                                }),
                              );
                            }}
                          />
                          <span aria-hidden="true" />
                        </label>
                      </div>
                    </div>
                  );
                })}
              </div>
            </div>
            <p className="workspace-permissions-note">Disabling a workspace skill falls back to a matching user skill if one exists.</p>
          </section>
          </>
          )}
          </div>
        </div>

        {/* Sticky Footer Action Bar */}
        <footer className="workspace-settings-footer" data-dirty={dirty || undefined}>
          <div className="workspace-footer-status" data-tone={statusTone}>
            {statusTone === "saved" ? (
              <Check size={14} className="workspace-status-check" aria-hidden="true" />
            ) : (
              <span className="workspace-status-dot" aria-hidden="true" />
            )}
            <span role={error ? "alert" : "status"} className={error ? "field-error" : ""}>
              {statusText}
            </span>
          </div>
          <div className="workspace-footer-actions">
            <button
              type="button"
              className="secondary-button"
              disabled={!dirty || saving}
              onClick={() => {
                loadFields(saved);
                setOverrideKeys([...savedKeys]);
                setError("");
                setNotice("");
              }}
            >
              <RotateCcw size={13} aria-hidden="true" />
              Reset
            </button>
            <button className="primary-button" type="submit" disabled={!valid || !dirty || saving || running}>
              {saving ? "Saving…" : "Save changes"}
            </button>
          </div>
        </footer>
      </form>
    </section>
  );
}
