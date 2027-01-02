import { useEffect, useRef, useState } from "react";
import { AlertTriangle, Folder, ShieldAlert, X } from "lucide-react";
import type { WorkspaceTrustSkill } from "../../api/types";
import { repoName } from "../../config";
import "./WorkspaceSkillsTrustDialog.css";

export interface WorkspaceSkillsTrustDialogProps {
  workspacePath: string;
  skills: WorkspaceTrustSkill[];
  onDecision: (trust: boolean) => Promise<void>;
  onClose: () => void;
}

export function WorkspaceSkillsTrustDialog({
  workspacePath,
  skills,
  onDecision,
  onClose,
}: WorkspaceSkillsTrustDialogProps) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [saving, setSaving] = useState<"trust" | "disable" | null>(null);
  const [error, setError] = useState("");
  const locked = saving !== null;
  const hasOverride = skills.some((skill) => skill.overrides_user_skill);

  useEffect(() => {
    const element = dialog.current;
    if (!element) return;
    if (typeof element.showModal === "function") {
      if (!element.open) element.showModal();
    } else {
      element.setAttribute("open", "");
    }
    return () => {
      if (typeof element.close === "function") {
        if (element.open) element.close();
      } else {
        element.removeAttribute("open");
      }
    };
  }, []);

  async function handleChoice(trust: boolean) {
    if (locked) return;
    setSaving(trust ? "trust" : "disable");
    setError("");
    try {
      await onDecision(trust);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : String(cause));
      setSaving(null);
    }
  }

  return (
    <dialog
      ref={dialog}
      className="settings-dialog workspace-trust-dialog"
      aria-labelledby="workspace-trust-title"
      onCancel={(event) => {
        event.preventDefault();
        if (!locked) onClose();
      }}
    >
      <div className="dialog-heading">
        <div className="workspace-trust-heading">
          <span className="workspace-trust-icon" aria-hidden="true">
            <ShieldAlert size={18} />
          </span>
          <div>
            <span className="eyebrow">WORKSPACE SKILLS</span>
            <h2 id="workspace-trust-title">Do you trust workspace skills in this repository?</h2>
          </div>
        </div>
        <button
          type="button"
          className="icon-button"
          disabled={locked}
          onClick={onClose}
          aria-label="Close workspace skills trust prompt"
        >
          <X size={17} />
        </button>
      </div>

      <div className="workspace-trust-repo" title={workspacePath}>
        <Folder size={13} aria-hidden="true" />
        <span className="workspace-trust-repo-name">{repoName(workspacePath)}</span>
        <span className="workspace-trust-repo-path">{workspacePath}</span>
      </div>

      <p className="workspace-trust-intro">
        This repository defines {skills.length === 1 ? "a workspace skill" : `${skills.length} workspace skills`} that can
        add instructions to the agent. Only trust skills from repositories you know and review.
      </p>

      {hasOverride && (
        <div className="workspace-trust-override-banner" role="note">
          <AlertTriangle size={15} aria-hidden="true" />
          <span>
            One or more repository skills share a name with your personal skills and will override them if trusted.
          </span>
        </div>
      )}

      <ul className="workspace-trust-skill-list" aria-label="Discovered workspace skills">
        {skills.map((skill) => {
          const hasRisk = skill.risk_level === "medium" || skill.risk_level === "high";
          const findings = hasRisk ? (skill.risk_findings ?? []) : [];
          return (
            <li
              key={`${skill.source}:${skill.name}`}
              className="workspace-trust-skill-item"
              data-overrides={skill.overrides_user_skill || undefined}
              data-risk={hasRisk ? skill.risk_level : undefined}
            >
              <div className="workspace-trust-skill-header">
                <code className="workspace-trust-skill-name">{skill.name}</code>
                <span className="workspace-trust-skill-source">.{skill.source}</span>
                {hasRisk && (
                  <span
                    className={`workspace-trust-risk-badge workspace-trust-risk-badge--${skill.risk_level}`}
                  >
                    <ShieldAlert size={11} aria-hidden="true" />
                    {skill.risk_level === "high" ? "High risk" : "Medium risk"}
                  </span>
                )}
                {skill.overrides_user_skill && (
                  <span className="workspace-trust-override-badge">
                    <AlertTriangle size={11} aria-hidden="true" />
                    Overrides your personal skill
                  </span>
                )}
              </div>
              {skill.description && (
                <p className="workspace-trust-skill-desc">{skill.description}</p>
              )}
              {findings.length > 0 && (
                <ul className="workspace-trust-risk-findings" aria-label={`Risk findings for ${skill.name}`}>
                  {findings.map((finding, index) => (
                    <li key={index}>{finding}</li>
                  ))}
                </ul>
              )}
            </li>
          );
        })}
      </ul>

      {error && (
        <p className="field-error" role="alert">
          {error}
        </p>
      )}

      <div className="dialog-footer">
        <button
          type="button"
          className="secondary-button"
          disabled={locked}
          onClick={() => void handleChoice(false)}
        >
          {saving === "disable" ? "Saving…" : "Keep Disabled"}
        </button>
        <button
          type="button"
          className="primary-button"
          disabled={locked}
          onClick={() => void handleChoice(true)}
        >
          {saving === "trust" ? "Saving…" : "Trust Workspace Skills"}
        </button>
      </div>
    </dialog>
  );
}
