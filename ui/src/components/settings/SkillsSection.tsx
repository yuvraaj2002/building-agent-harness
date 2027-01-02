import { useState, type ReactNode } from "react";
import { Bot, Check, ChevronRight, Layers, Search, ShieldCheck, ShieldOff, SlidersHorizontal, Sparkles } from "lucide-react";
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
  const forceAdvancedOpen = hasCatalogOverride || !maxSkillDescriptionValid || !maxSkillCatalogValid;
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
    <>
      {/* 0. Workspace skill trust gate */}
      <section className="workspace-settings-section" aria-labelledby="workspace-skill-trust-heading">
        <div className="workspace-section-header">
          <div className="workspace-section-title">
            <span className="workspace-section-icon" aria-hidden="true"><ShieldCheck size={15} /></span>
            <div>
              <h3 id="workspace-skill-trust-heading">Workspace skill trust</h3>
              <p>Allow repository-level skills (.agents, .claude, .codex) to load in this workspace.</p>
            </div>
          </div>
          <span className="workspace-trust-status-pill" data-status={trustStatus}>
            {trustStatus === "trusted" ? "Trusted" : trustStatus === "disabled" ? "Disabled" : "Undecided"}
          </span>
        </div>

        {!sessionId ? (
          <div className="skills-trust-controls" role="group" aria-label="Workspace skill trust">
            <button
              type="button"
              className="skills-trust-option"
              aria-pressed={trustWorkspaceSkills === true}
              data-active={trustWorkspaceSkills === true || undefined}
              disabled={locked("trust_workspace_skills")}
              onClick={() => onTrustWorkspaceSkillsChange?.(true)}
            >
              <ShieldCheck size={14} aria-hidden="true" />
              <span>Trust workspace skills</span>
            </button>
            <button
              type="button"
              className="skills-trust-option"
              aria-pressed={trustWorkspaceSkills === false}
              data-active={trustWorkspaceSkills === false || undefined}
              disabled={locked("trust_workspace_skills")}
              onClick={() => onTrustWorkspaceSkillsChange?.(false)}
            >
              <ShieldOff size={14} aria-hidden="true" />
              <span>Keep disabled</span>
            </button>
          </div>
        ) : (
          <p className="workspace-permissions-note">Managed at the workspace level.</p>
        )}
      </section>

      {/* 1. Compact inline source chip bar */}
      <section className="workspace-settings-section" aria-labelledby="skill-discovery-heading">
        <div className="workspace-section-header">
          <div className="workspace-section-title">
            <span className="workspace-section-icon" aria-hidden="true"><Layers size={15} /></span>
            <div>
              <h3 id="skill-discovery-heading">Skill sources</h3>
              <p>Choose which skill directories are discovered {sessionId ? "in this session" : "in this workspace"}.</p>
            </div>
          </div>
          {inheritance("skill_sources")}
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
        <p className="workspace-permissions-note">Precedence: Workspace before User · Agents → Claude → Codex</p>
      </section>

      {/* 1b. Skill search mode & embedding index status */}
      <section className="workspace-settings-section" aria-labelledby="skill-search-heading">
        <div className="workspace-section-header">
          <div className="workspace-section-title">
            <span className="workspace-section-icon" aria-hidden="true"><Search size={15} /></span>
            <div>
              <h3 id="skill-search-heading">Skill search</h3>
              <p>Choose how overflow or on-demand skills are retrieved via <code>search_skills</code>.</p>
            </div>
          </div>
          <div className="workspace-section-actions">
            {inheritance("skill_search_mode")}
          </div>
        </div>

        <div className="workspace-settings-card">
          <div className="workspace-setting-row">
            <div className="workspace-setting-meta">
              <div className="workspace-setting-label-row">
                <span id="settings-skill-search-mode-label">Skill search mode</span>
              </div>
              <p>Hybrid combines keyword matching with local semantic embeddings using Reciprocal Rank Fusion.</p>
            </div>
            <div className="workspace-setting-control">
              <div
                className="skills-search-segmented"
                role="group"
                aria-labelledby="settings-skill-search-mode-label"
              >
                <button
                  type="button"
                  className="skills-search-option"
                  aria-pressed={skillSearchMode === "hybrid"}
                  data-active={skillSearchMode === "hybrid" || undefined}
                  disabled={searchModeLocked}
                  onClick={() => onSkillSearchModeChange("hybrid")}
                >
                  Hybrid (RRF)
                </button>
                <button
                  type="button"
                  className="skills-search-option"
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

          {indexStatusPill && (
            <div className="skills-index-status-row">
              <span className="skills-index-status-label">Embedding index</span>
              <span className="skills-index-status-pill" data-status={indexStatusPill.tone} role="status">
                {indexStatusPill.label}
              </span>
            </div>
          )}
        </div>

        {sessionId && skillSearchStatus && skillSearchStatus.omitted_count > 0 && (
          <p className="skills-overflow-notice" role="status">
            {skillSearchStatus.omitted_count}{" "}
            {skillSearchStatus.omitted_count === 1 ? "skill exceeds" : "skills exceed"} the Level-1 catalog budget and{" "}
            {skillSearchStatus.omitted_count === 1 ? "is" : "are"} discovered via <code>search_skills</code>.
          </p>
        )}
      </section>

      {/* 2. Individual skills centerpiece */}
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
                onChange={event => onSkillQueryChange(event.target.value)}
              />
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
        <p className="workspace-permissions-note">Disabling a workspace skill falls back to a matching user skill if one exists.</p>
      </section>

      {/* 3. Collapsible Advanced disclosure */}
      <section className="workspace-settings-section" aria-label="Advanced prompt catalog limits">
        <details
          className="skills-advanced"
          open={isAdvancedOpen}
          onToggle={event => setAdvancedOpen(event.currentTarget.open)}
        >
          <summary className="skills-advanced-summary">
            <span className="skills-advanced-summary-left">
              <ChevronRight size={14} className="skills-advanced-chevron" aria-hidden="true" />
              <SlidersHorizontal size={14} className="skills-advanced-icon" aria-hidden="true" />
              <span className="skills-advanced-title">Advanced · Prompt catalog limits</span>
            </span>
            <span
              className="skills-advanced-pill"
              data-invalid={(!maxSkillDescriptionValid || !maxSkillCatalogValid) || undefined}
            >
              {formatCharCount(maxSkillDescriptionChars)} / {formatCharCount(maxSkillCatalogChars)} chars
            </span>
          </summary>

          <div className="skills-advanced-body">
            <p className="skills-advanced-intro">
              Limit how much skill text is included in the system prompt. Extra skills remain searchable on demand.
            </p>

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
    </>
  );
}
