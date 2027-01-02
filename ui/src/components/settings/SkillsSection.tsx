import { useState, type ReactNode } from "react";
import { Bot, Check, ChevronRight, Search, ShieldCheck, ShieldOff, SlidersHorizontal, X } from "lucide-react";
import type { SkillSummary } from "../../api/client";
import type { DisabledSkillRef, SkillSearchMode, SkillSearchStatus, SkillSource } from "../../api/types";
import "./SkillsSection.css";

const SKILL_SOURCE_OPTIONS: ReadonlyArray<{ id: SkillSource; label: string; dir: string }> = [
  { id: "agents", label: "Agents", dir: ".agents" },
  { id: "claude", label: "Claude", dir: ".claude" },
  { id: "codex", label: "Codex", dir: ".codex" },
];

function skillRefKey(ref: Pick<DisabledSkillRef, "name" | "scope" | "source">): string {
  return `${ref.name}\0${ref.scope}\0${ref.source}`;
}

function formatCharCount(raw: string): string {
  const trimmed = raw.trim();
  if (!/^\d+$/.test(trimmed)) return trimmed || "—";
  return Number(trimmed).toLocaleString("en-US");
}

function SourceLogo({ source }: { source: SkillSource }) {
  if (source === "agents") {
    return <Bot size={14} className="skill-source-logo" aria-hidden="true" />;
  }
  if (source === "claude") {
    return <img className="skill-source-logo" src="/providers/claude.svg" alt="" aria-hidden="true" />;
  }
  return <span className="skill-source-logo skill-source-openai" aria-hidden="true" />;
}

export interface SkillsSectionProps {
  sessionId?: string;
  trustWorkspaceSkills?: boolean | null;
  skillSources: SkillSource[];
  disabledSkillKeySet: Set<string>;
  disabledSkillCount: number;
  mergedSkills: SkillSummary[];
  filteredSkills: SkillSummary[];
  skillCatalogLoading: boolean;
  skillCatalogError: string;
  skillQuery: string;
  skillSearchMode: SkillSearchMode;
  skillSearchStatus?: SkillSearchStatus | null;
  maxSkillDescriptionChars: string;
  maxSkillCatalogChars: string;
  maxSkillDescriptionValid: boolean;
  maxSkillCatalogValid: boolean;
  hasCatalogOverride: boolean;
  hasSearchModeOverride?: boolean;
  locked: (key: string) => boolean;
  inheritance: (key: string) => ReactNode;
  onToggleSource: (source: SkillSource) => void;
  onToggleSkill: (ref: DisabledSkillRef) => void;
  onSkillQueryChange: (query: string) => void;
  onSkillSearchModeChange: (mode: SkillSearchMode) => void;
  onMaxSkillDescriptionChange: (value: string) => void;
  onMaxSkillCatalogChange: (value: string) => void;
  onTrustWorkspaceSkillsChange?: (trust: boolean) => void;
}

export function SkillsSection({
  sessionId,
  trustWorkspaceSkills,
  skillSources,
  disabledSkillKeySet,
  disabledSkillCount,
  mergedSkills,
  filteredSkills,
  skillCatalogLoading,
  skillCatalogError,
  skillQuery,
  skillSearchMode,
  skillSearchStatus,
  maxSkillDescriptionChars,
  maxSkillCatalogChars,
  maxSkillDescriptionValid,
  maxSkillCatalogValid,
  hasCatalogOverride,
  hasSearchModeOverride,
  locked,
  inheritance,
  onToggleSource,
  onToggleSkill,
  onSkillQueryChange,
  onSkillSearchModeChange,
  onMaxSkillDescriptionChange,
  onMaxSkillCatalogChange,
  onTrustWorkspaceSkillsChange,
}: SkillsSectionProps) {
  const [advancedOpen, setAdvancedOpen] = useState(false);
  const forceAdvancedOpen = hasCatalogOverride || Boolean(hasSearchModeOverride) || !maxSkillDescriptionValid || !maxSkillCatalogValid;
  const isAdvancedOpen = advancedOpen || forceAdvancedOpen;

  const sourcesLocked = locked("skill_sources");
  const skillsLocked = locked("disabled_skills");
  const searchModeLocked = locked("skill_search_mode");
  const descLocked = locked("max_skill_description_chars");
  const catalogLocked = locked("max_skill_catalog_chars");

  const indexStatusPill = (() => {
    if (!sessionId || !skillSearchStatus) return null;
    if (!skillSearchStatus.fastembed_available) {
      return {
        tone: "fallback" as const,
        label: "Keyword fallback active (fastembed not installed)",
      };
    }
    if (skillSearchStatus.pending_count > 0) {
      return {
        tone: "indexing" as const,
        label: `Indexing in background (${skillSearchStatus.indexed_count}/${skillSearchStatus.total_model_invocable})...`,
      };
    }
    return {
      tone: "ready" as const,
      label: `Ready · ${skillSearchStatus.indexed_count}/${skillSearchStatus.total_model_invocable} indexed (${skillSearchStatus.model_id})`,
    };
  })();

  const workspaceSkills = filteredSkills.filter(skill => skill.scope === "workspace");
  const userSkills = filteredSkills.filter(skill => skill.scope === "user");
  const showGroupHeaders = workspaceSkills.length > 0 && userSkills.length > 0;

  function renderSkillRow(skill: SkillSummary) {
    const key = skillRefKey(skill);
    const isInvalid = Boolean(skill.invalid);
    const isOversized = Boolean(skill.oversized);
    const isDisabled = disabledSkillKeySet.has(key);
    const shadows = !isDisabled && !isInvalid ? (skill.shadows ?? []) : [];
    const invalidBadgeLabel = isOversized && skill.size_bytes != null && skill.max_bytes != null
      ? `Oversized (${skill.size_bytes.toLocaleString("en-US")} / ${skill.max_bytes.toLocaleString("en-US")} B)`
      : isOversized
        ? "Oversized"
        : "Invalid";
    const invalidNotice = isOversized && skill.size_bytes != null && skill.max_bytes != null
      ? `Excluded from agent catalog — ${skill.size_bytes.toLocaleString("en-US")} bytes exceeds ${skill.max_bytes.toLocaleString("en-US")} byte limit.`
      : `Excluded from agent catalog${skill.reason ? ` — ${skill.reason}` : "."}`;

    return (
      <div
        className="skills-row"
        key={key}
        data-disabled={isDisabled || undefined}
        data-invalid={isInvalid || undefined}
      >
        <div className="skills-row-main">
          <div className="skills-row-header">
            <code className="skills-row-name">{skill.name}</code>
            <span className="skills-row-origin">
              {skill.scope} · .{skill.source}
            </span>
            {isInvalid && (
              <span
                className="workspace-skill-badge"
                data-invalid="true"
                title={skill.reason || invalidNotice}
              >
                {invalidBadgeLabel}
              </span>
            )}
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
          </div>
          {isInvalid ? (
            <p className="workspace-skill-warning-note" title={invalidNotice}>{invalidNotice}</p>
          ) : (
            skill.description && (
              <p className="workspace-skill-desc" title={skill.description}>{skill.description}</p>
            )
          )}
        </div>
        <div className="workspace-tool-controls">
          <label className="workspace-toggle">
            <input
              type="checkbox"
              role="switch"
              aria-label={`Enable skill ${skill.name} (${skill.scope}, ${skill.source})`}
              checked={!isDisabled && !isInvalid}
              disabled={skillsLocked || isInvalid}
              onChange={() =>
                onToggleSkill({
                  name: skill.name,
                  scope: skill.scope,
                  source: skill.source,
                })
              }
            />
            <span aria-hidden="true" />
          </label>
        </div>
      </div>
    );
  }

  const trustStatus = trustWorkspaceSkills === true
    ? "trusted"
    : trustWorkspaceSkills === false
      ? "disabled"
      : "undecided";

  return (
    <div className="skills-page">
      {/* 1. Discovery: compact card merging workspace trust and skill sources */}
      <section className="skills-section" aria-labelledby="skill-discovery-heading">
        <div className="skills-section-header">
          <h3 id="skill-discovery-heading" className="skills-section-title">Discovery</h3>
          <div className="skills-section-meta">
            {inheritance("skill_sources")}
          </div>
        </div>

        <div className="workspace-settings-card">
          <div className="skills-compact-row">
            <div className="skills-compact-meta">
              <span className="skills-row-label">Workspace trust</span>
              <span className="workspace-trust-status-pill" data-status={trustStatus}>
                {trustStatus === "trusted" ? "Trusted" : trustStatus === "disabled" ? "Disabled" : "Undecided"}
              </span>
            </div>
            <div className="skills-compact-control">
              {!sessionId ? (
                <div className="skills-segmented" role="group" aria-label="Workspace skill trust">
                  <button
                    type="button"
                    className="skills-segment"
                    aria-pressed={trustWorkspaceSkills === true}
                    data-active={trustWorkspaceSkills === true || undefined}
                    disabled={locked("trust_workspace_skills")}
                    onClick={() => onTrustWorkspaceSkillsChange?.(true)}
                  >
                    <ShieldCheck size={13} aria-hidden="true" />
                    <span>Trust workspace skills</span>
                  </button>
                  <button
                    type="button"
                    className="skills-segment"
                    aria-pressed={trustWorkspaceSkills === false}
                    data-active={trustWorkspaceSkills === false || undefined}
                    disabled={locked("trust_workspace_skills")}
                    onClick={() => onTrustWorkspaceSkillsChange?.(false)}
                  >
                    <ShieldOff size={13} aria-hidden="true" />
                    <span>Keep disabled</span>
                  </button>
                </div>
              ) : (
                <span className="skills-inline-note">Managed at the workspace level.</span>
              )}
            </div>
          </div>

          <div className="skills-compact-row skills-sources-row">
            <div className="skills-compact-meta skills-compact-meta-stacked">
              <span className="skills-row-label">Sources</span>
              <span className="skills-precedence-note">Precedence: Workspace before User · Agents → Claude → Codex</span>
            </div>
            <div className="skills-source-bar" role="group" aria-label="Skill source directories">
              {SKILL_SOURCE_OPTIONS.map(({ id, label, dir }) => {
                const checked = skillSources.includes(id);
                return (
                  <label
                    key={id}
                    className="skills-source-chip"
                    data-checked={checked || undefined}
                    data-disabled={sourcesLocked || undefined}
                  >
                    <input
                      type="checkbox"
                      aria-label={`${label} (${dir})`}
                      checked={checked}
                      disabled={sourcesLocked}
                      onChange={() => onToggleSource(id)}
                    />
                    <SourceLogo source={id} />
                    <span className="skills-source-label">{label}</span>
                    <span className="skills-source-sep" aria-hidden="true">·</span>
                    <code className="skills-source-dir">{dir}</code>
                    <span className="skills-source-check" aria-hidden="true">
                      {checked && <Check size={11} strokeWidth={2.5} />}
                    </span>
                  </label>
                );
              })}
            </div>
          </div>
        </div>
      </section>

      {/* 2. Skills centerpiece */}
      <section className="skills-section" aria-labelledby="individual-skills-heading">
        <div className="skills-section-header">
          <h3 id="individual-skills-heading" className="skills-section-title">Skills</h3>
          <div className="skills-section-meta">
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
                onChange={event => onSkillQueryChange(event.target.value)}
              />
              {skillQuery && (
                <button
                  type="button"
                  className="skills-search-clear"
                  aria-label="Clear filter"
                  onClick={() => onSkillQueryChange("")}
                >
                  <X size={13} aria-hidden="true" />
                </button>
              )}
            </div>
          )}

          <div className="skills-list">
            {skillCatalogLoading && mergedSkills.length === 0 ? (
              <p className="workspace-tool-empty">Loading discovered skills…</p>
            ) : mergedSkills.length === 0 ? (
              <p className="workspace-tool-empty">
                {sessionId ? "No skills discovered." : "Open a session to browse discovered skills."}
              </p>
            ) : filteredSkills.length === 0 ? (
              <p className="workspace-tool-empty">No skills match “{skillQuery}”.</p>
            ) : showGroupHeaders ? (
              <>
                <div className="skills-group">
                  <div className="skills-group-header">
                    <span>Workspace</span>
                    <span className="skills-group-count">{workspaceSkills.length}</span>
                  </div>
                  {workspaceSkills.map(renderSkillRow)}
                </div>
                <div className="skills-group">
                  <div className="skills-group-header">
                    <span>User</span>
                    <span className="skills-group-count">{userSkills.length}</span>
                  </div>
                  {userSkills.map(renderSkillRow)}
                </div>
              </>
            ) : (
              filteredSkills.map(renderSkillRow)
            )}
          </div>
        </div>
      </section>

      {/* 3. Collapsible Advanced disclosure: search mode, index status, catalog limits */}
      <section className="skills-section" aria-label="Advanced search and catalog limits">
        <details
          className="skills-advanced"
          open={isAdvancedOpen}
          onToggle={event => setAdvancedOpen(event.currentTarget.open)}
        >
          <summary className="skills-advanced-summary">
            <span className="skills-advanced-summary-left">
              <ChevronRight size={14} className="skills-advanced-chevron" aria-hidden="true" />
              <SlidersHorizontal size={14} className="skills-advanced-icon" aria-hidden="true" />
              <span className="skills-advanced-title">Advanced · Search & catalog</span>
            </span>
            <span className="skills-advanced-pills">
              <span className="skills-advanced-pill">
                {skillSearchMode === "hybrid" ? "Hybrid RRF" : "Keyword"}
              </span>
              {sessionId && skillSearchStatus && skillSearchStatus.omitted_count > 0 && (
                <span className="skills-advanced-pill">
                  +{skillSearchStatus.omitted_count} overflow
                </span>
              )}
              <span
                className="skills-advanced-pill"
                data-invalid={(!maxSkillDescriptionValid || !maxSkillCatalogValid) || undefined}
              >
                {formatCharCount(maxSkillDescriptionChars)} / {formatCharCount(maxSkillCatalogChars)} chars
              </span>
            </span>
          </summary>

          <div className="skills-advanced-body">
            <div className="workspace-setting-row">
              <div className="workspace-setting-meta">
                <div className="workspace-setting-label-row">
                  <span id="settings-skill-search-mode-label">Skill search mode</span>
                  {inheritance("skill_search_mode")}
                </div>
                <p>Hybrid combines keyword matching with local embeddings via RRF.</p>
              </div>
              <div className="workspace-setting-control">
                <div
                  className="skills-segmented"
                  role="group"
                  aria-labelledby="settings-skill-search-mode-label"
                >
                  <button
                    type="button"
                    className="skills-segment"
                    aria-pressed={skillSearchMode === "hybrid"}
                    data-active={skillSearchMode === "hybrid" || undefined}
                    disabled={searchModeLocked}
                    onClick={() => onSkillSearchModeChange("hybrid")}
                  >
                    Hybrid (RRF)
                  </button>
                  <button
                    type="button"
                    className="skills-segment"
                    aria-pressed={skillSearchMode === "keyword"}
                    data-active={skillSearchMode === "keyword" || undefined}
                    disabled={searchModeLocked}
                    onClick={() => onSkillSearchModeChange("keyword")}
                  >
                    Keyword Only
                  </button>
                </div>
              </div>
            </div>

            {(indexStatusPill || (sessionId && skillSearchStatus && skillSearchStatus.omitted_count > 0)) && (
              <div className="skills-index-status-block">
                {indexStatusPill && (
                  <div className="skills-index-status-row">
                    <span className="skills-index-status-label">Embedding index</span>
                    <span className="skills-index-status-pill" data-status={indexStatusPill.tone} role="status">
                      {indexStatusPill.label}
                    </span>
                  </div>
                )}
                {sessionId && skillSearchStatus && skillSearchStatus.omitted_count > 0 && (
                  <p className="skills-overflow-notice" role="status">
                    {skillSearchStatus.omitted_count}{" "}
                    {skillSearchStatus.omitted_count === 1 ? "skill exceeds" : "skills exceed"} the Level-1 catalog budget and{" "}
                    {skillSearchStatus.omitted_count === 1 ? "is" : "are"} discovered via <code>search_skills</code>.
                  </p>
                )}
              </div>
            )}

            <div className="workspace-setting-row">
              <div className="workspace-setting-meta">
                <div className="workspace-setting-label-row">
                  <label htmlFor="settings-max-skill-description">Skill description limit</label>
                  {inheritance("max_skill_description_chars")}
                </div>
                <p>Maximum characters per skill description in the prompt (min 40, default 160).</p>
              </div>
              <div className="workspace-setting-control">
                <div
                  className="workspace-compact-input"
                  data-invalid={!maxSkillDescriptionValid || undefined}
                  data-disabled={descLocked || undefined}
                >
                  <input
                    type="text"
                    id="settings-max-skill-description"
                    aria-label="Skill description limit"
                    inputMode="numeric"
                    required
                    aria-invalid={!maxSkillDescriptionValid}
                    value={maxSkillDescriptionChars}
                    disabled={descLocked}
                    onChange={event => onMaxSkillDescriptionChange(event.target.value)}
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
                <p>Total character budget for listed skills before overflow skills are searched on demand (min 200, default 4,000).</p>
              </div>
              <div className="workspace-setting-control">
                <div
                  className="workspace-compact-input"
                  data-invalid={!maxSkillCatalogValid || undefined}
                  data-disabled={catalogLocked || undefined}
                >
                  <input
                    type="text"
                    id="settings-max-skill-catalog"
                    aria-label="Skill catalog budget"
                    inputMode="numeric"
                    required
                    aria-invalid={!maxSkillCatalogValid}
                    value={maxSkillCatalogChars}
                    disabled={catalogLocked}
                    onChange={event => onMaxSkillCatalogChange(event.target.value)}
                  />
                  <span className="workspace-input-unit">chars</span>
                </div>
              </div>
            </div>
          </div>
        </details>
      </section>
    </div>
  );
}
