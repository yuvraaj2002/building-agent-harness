import { useEffect, useState } from "react";
import {
  AlertCircle, Check, Gauge, Layers,
  RotateCcw, ShieldCheck, SlidersHorizontal, Sparkles,
} from "lucide-react";
import { ApiError, getWorkspaceSettings, registerWorkspace, saveWorkspaceSettings, getSessionSettings, saveSessionSettings, listSkills, getSkillSearchStatus, type SkillSummary } from "../api/client";
import type { WorkspaceSettings, SessionSettings, SkillSearchMode, SkillSearchStatus, SkillSource, DisabledSkillRef } from "../api/types";
import { BUILTIN_TOOL_NAMES } from "../config";
import { RunLimitsSection } from "./settings/RunLimitsSection";
import { ContextCompactionSection } from "./settings/ContextCompactionSection";
import { ToolsApprovalsSection } from "./settings/ToolsApprovalsSection";
import { SkillsSection } from "./settings/SkillsSection";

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
  { id: "skills", label: "Skills", icon: Sparkles, keys: ["skill_sources", "disabled_skills", "skill_search_mode", "max_skill_description_chars", "max_skill_catalog_chars"] },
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
const DEFAULT_SKILL_SEARCH_MODE: SkillSearchMode = "hybrid";

function normalizeSkillSearchMode(mode: SkillSearchMode | undefined | null): SkillSearchMode {
  return mode === "keyword" ? "keyword" : "hybrid";
}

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
  const [skillSearchMode, setSkillSearchMode] = useState<SkillSearchMode>(DEFAULT_SKILL_SEARCH_MODE);
  const [skillSearchStatus, setSkillSearchStatus] = useState<SkillSearchStatus | null>(null);
  const [maxSkillDescriptionChars, setMaxSkillDescriptionChars] = useState("");
  const [maxSkillCatalogChars, setMaxSkillCatalogChars] = useState("");
  const [trustWorkspaceSkills, setTrustWorkspaceSkills] = useState<boolean | null | undefined>(undefined);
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
    setSkillSearchMode(normalizeSkillSearchMode(settings.skill_search_mode));
    setMaxSkillDescriptionChars(String(settings.max_skill_description_chars ?? DEFAULT_MAX_SKILL_DESCRIPTION_CHARS));
    setMaxSkillCatalogChars(String(settings.max_skill_catalog_chars ?? DEFAULT_MAX_SKILL_CATALOG_CHARS));
    setTrustWorkspaceSkills(settings.trust_workspace_skills);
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
            ...(["disabled_tools", "tool_approval", "compaction_threshold_ratio", "tail_preservation_ratio", "max_tool_output_chars", "hot_tail_messages", "skill_sources", "disabled_skills", "skill_search_mode", "max_skill_description_chars", "max_skill_catalog_chars"] as const)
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
      setSkillSearchStatus(null);
      return;
    }
    const controller = new AbortController();
    setSkillCatalogLoading(true);
    setSkillCatalogError("");
    void (async () => {
      try {
        const [items, searchStatus] = await Promise.all([
          listSkills(sessionId, controller.signal, { includeDisabled: true }),
          getSkillSearchStatus(sessionId, controller.signal).catch(() => null),
        ]);
        if (!controller.signal.aborted) {
          setSkillCatalog(items);
          setSkillSearchStatus(searchStatus ?? null);
        }
      } catch (cause) {
        if (!controller.signal.aborted) {
          setSkillCatalog([]);
          setSkillSearchStatus(null);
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
  const savedSkillSearchMode = normalizeSkillSearchMode(saved?.skill_search_mode);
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
    || !sameSkillRefs(normalizedDisabledSkills, savedDisabledSkills)
    || skillSearchMode !== savedSkillSearchMode
    || trustWorkspaceSkills !== saved.trust_workspace_skills));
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
      || (skill.reason ?? "").toLowerCase().includes(normalizedSkillQuery)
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
              if (key === "skill_search_mode") setSkillSearchMode(normalizeSkillSearchMode(defaults.skill_search_mode));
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
        skill_search_mode: skillSearchMode,
        max_skill_description_chars: maxSkillDescriptionValue,
        max_skill_catalog_chars: maxSkillCatalogValue,
        ...(trustWorkspaceSkills !== undefined ? { trust_workspace_skills: trustWorkspaceSkills } : {}),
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
        delete next.skill_search_mode;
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
        if (overrideKeys.includes("skill_search_mode")) next.skill_search_mode = skillSearchMode;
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

            {currentSection === "limits" && (
              <RunLimitsSection
                sessionId={sessionId}
                steps={steps}
                seconds={seconds}
                stepsValid={stepsValid}
                secondsValid={secondsValid}
                stepsDisabled={locked("max_steps")}
                secondsDisabled={locked("max_run_seconds")}
                inheritance={inheritance}
                onStepsChange={(value) => {
                  markOverridden("max_steps");
                  setSteps(value);
                }}
                onSecondsChange={(value) => {
                  markOverridden("max_run_seconds");
                  setSeconds(value);
                }}
              />
            )}

            {currentSection === "context" && (
              <ContextCompactionSection
                sessionId={sessionId}
                compactionThreshold={compactionThreshold}
                tailPreservation={tailPreservation}
                maxToolOutputChars={maxToolOutputChars}
                hotTailMessages={hotTailMessages}
                compactionValue={compactionValue}
                tailValue={tailValue}
                savedCompaction={savedCompaction}
                savedTail={savedTail}
                compactionValid={compactionValid}
                tailValid={tailValid}
                maxToolOutputValid={maxToolOutputValid}
                hotTailValid={hotTailValid}
                visualThreshold={visualThreshold}
                visualTail={visualTail}
                tailStart={tailStart}
                clampedTailWidth={clampedTailWidth}
                locked={locked}
                inheritance={inheritance}
                onCompactionChange={(value) => {
                  markOverridden("compaction_threshold_ratio");
                  setCompactionThreshold(value);
                }}
                onTailChange={(value) => {
                  markOverridden("tail_preservation_ratio");
                  setTailPreservation(value);
                }}
                onMaxToolOutputChange={(value) => {
                  markOverridden("max_tool_output_chars");
                  setMaxToolOutputChars(value);
                }}
                onHotTailChange={(value) => {
                  markOverridden("hot_tail_messages");
                  setHotTailMessages(value);
                }}
              />
            )}

            {currentSection === "tools" && (
              <ToolsApprovalsSection
                mode={mode}
                approvalTools={approvalTools}
                disabledTools={disabledTools}
                savedApprovalTools={saved.tool_approval.tools}
                savedDisabledTools={saved.disabled_tools}
                builtInTools={BUILTIN_TOOL_NAMES}
                tools={tools}
                filteredTools={filteredTools}
                enabledCount={enabledCount}
                toolQuery={toolQuery}
                saving={saving}
                locked={locked}
                inheritance={inheritance}
                onModeChange={(nextMode) => {
                  markOverridden("tool_approval");
                  setMode(nextMode);
                }}
                onToggleApprovalTool={(name) => {
                  markOverridden("tool_approval");
                  setApprovalTools(current => toggleTool(current, name));
                }}
                onToggleDisabledTool={(name) => {
                  markOverridden("disabled_tools");
                  setDisabledTools(current => toggleTool(current, name));
                }}
                onToolQueryChange={setToolQuery}
              />
            )}

            {currentSection === "skills" && (
              <SkillsSection
                sessionId={sessionId}
                trustWorkspaceSkills={trustWorkspaceSkills}
                skillSources={skillSources}
                disabledSkillKeySet={disabledSkillKeySet}
                disabledSkillCount={disabledSkillCount}
                mergedSkills={mergedSkills}
                filteredSkills={filteredSkills}
                skillCatalogLoading={skillCatalogLoading}
                skillCatalogError={skillCatalogError}
                skillQuery={skillQuery}
                skillSearchMode={skillSearchMode}
                skillSearchStatus={skillSearchStatus}
                maxSkillDescriptionChars={maxSkillDescriptionChars}
                maxSkillCatalogChars={maxSkillCatalogChars}
                maxSkillDescriptionValid={maxSkillDescriptionValid}
                maxSkillCatalogValid={maxSkillCatalogValid}
                hasCatalogOverride={
                  overrideKeys.includes("max_skill_description_chars")
                  || overrideKeys.includes("max_skill_catalog_chars")
                }
                hasSearchModeOverride={overrideKeys.includes("skill_search_mode")}
                locked={locked}
                inheritance={inheritance}
                onToggleSource={(id) => {
                  markOverridden("skill_sources");
                  setSkillSources(current =>
                    normalizeSkillSources(
                      current.includes(id)
                        ? current.filter(source => source !== id)
                        : [...current, id],
                    ),
                  );
                }}
                onToggleSkill={(ref) => {
                  markOverridden("disabled_skills");
                  setDisabledSkills(current => toggleDisabledSkill(current, ref));
                }}
                onSkillQueryChange={setSkillQuery}
                onSkillSearchModeChange={(nextMode) => {
                  markOverridden("skill_search_mode");
                  setSkillSearchMode(nextMode);
                }}
                onMaxSkillDescriptionChange={(value) => {
                  markOverridden("max_skill_description_chars");
                  setMaxSkillDescriptionChars(value);
                }}
                onMaxSkillCatalogChange={(value) => {
                  markOverridden("max_skill_catalog_chars");
                  setMaxSkillCatalogChars(value);
                }}
                onTrustWorkspaceSkillsChange={(value) => {
                  setNotice("");
                  setTrustWorkspaceSkills(value);
                }}
              />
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
