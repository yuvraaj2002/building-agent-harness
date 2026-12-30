import type { ReactNode } from "react";
import { ListChecks, Lock, Search, X, Zap } from "lucide-react";
import type { WorkspaceSettings } from "../../api/types";
import "./ToolsApprovalsSection.css";

export type ApprovalMode = WorkspaceSettings["tool_approval"]["mode"];

export interface ToolsApprovalsSectionProps {
  mode: ApprovalMode;
  approvalTools: string[];
  disabledTools: string[];
  savedApprovalTools: string[];
  savedDisabledTools: string[];
  builtInTools: readonly string[];
  tools: string[];
  filteredTools: string[];
  enabledCount: number;
  toolQuery: string;
  saving: boolean;
  locked: (key: string) => boolean;
  inheritance: (key: string) => ReactNode;
  onModeChange: (mode: ApprovalMode) => void;
  onToggleApprovalTool: (name: string) => void;
  onToggleDisabledTool: (name: string) => void;
  onToolQueryChange: (query: string) => void;
}

const APPROVAL_MODES: ReadonlyArray<{
  value: ApprovalMode;
  label: string;
  hint: string;
  icon: typeof Zap;
}> = [
  {
    value: "never",
    label: "Never ask",
    hint: "Enabled tools run immediately without prompting.",
    icon: Zap,
  },
  {
    value: "selected",
    label: "Selected tools",
    hint: "Only tools marked Ask below require confirmation before running.",
    icon: ListChecks,
  },
  {
    value: "always",
    label: "Always ask",
    hint: "Every enabled tool pauses for confirmation before running.",
    icon: Lock,
  },
];

export function ToolsApprovalsSection({
  mode,
  approvalTools,
  disabledTools,
  savedApprovalTools,
  savedDisabledTools,
  builtInTools,
  tools,
  filteredTools,
  enabledCount,
  toolQuery,
  saving,
  locked,
  inheritance,
  onModeChange,
  onToggleApprovalTool,
  onToggleDisabledTool,
  onToolQueryChange,
}: ToolsApprovalsSectionProps) {
  const activeMode = APPROVAL_MODES.find(option => option.value === mode) ?? APPROVAL_MODES[0];
  const approvalLocked = locked("tool_approval");
  const disabledToolsLocked = locked("disabled_tools");

  return (
    <div className="tools-approvals">
      <fieldset className="tools-section" disabled={saving}>
        <div className="tools-section-header">
          <legend className="tools-section-title">Tool approval</legend>
          {inheritance("tool_approval")}
        </div>

        <div className="tools-segmented" data-disabled={approvalLocked || undefined}>
          {APPROVAL_MODES.map(({ value, label, icon: Icon }) => {
            const selected = mode === value;
            return (
              <label
                key={value}
                className="tools-segment"
                data-selected={selected || undefined}
              >
                <input
                  type="radio"
                  name="workspace-approval"
                  value={value}
                  checked={selected}
                  disabled={approvalLocked}
                  onChange={() => onModeChange(value)}
                />
                <Icon size={13} aria-hidden="true" />
                <span>{label}</span>
              </label>
            );
          })}
        </div>

        <p className="tools-policy-hint">{activeMode.hint}</p>
      </fieldset>

      <section className="tools-section" aria-labelledby="tool-permissions-heading">
        <div className="tools-section-header">
          <h3 id="tool-permissions-heading" className="tools-section-title">
            Tool permissions
          </h3>
          <div className="tools-section-meta">
            {inheritance("disabled_tools")}
            <span className="tools-count">
              {enabledCount} / {tools.length} enabled
            </span>
          </div>
        </div>

        <div className="tools-card">
          <div className="tools-search">
            <Search size={14} aria-hidden="true" />
            <input
              type="search"
              aria-label="Filter tools"
              placeholder="Filter tools…"
              value={toolQuery}
              onChange={event => onToolQueryChange(event.target.value)}
            />
            {toolQuery && (
              <button
                type="button"
                className="tools-search-clear"
                aria-label="Clear filter"
                onClick={() => onToolQueryChange("")}
              >
                <X size={13} aria-hidden="true" />
              </button>
            )}
          </div>

          <div className="tools-list">
            {filteredTools.length === 0 ? (
              <p className="tools-empty">No tools match “{toolQuery}”.</p>
            ) : (
              filteredTools.map(name => {
                const builtIn = builtInTools.includes(name);
                const disabled = disabledTools.includes(name);
                const askChecked = approvalTools.includes(name);
                const askDisabled =
                  saving ||
                  approvalLocked ||
                  disabled ||
                  (!builtIn && !savedApprovalTools.includes(name));
                const switchDisabled =
                  saving ||
                  disabledToolsLocked ||
                  (!builtIn && !savedDisabledTools.includes(name));
                const showAlwaysApprovalBadge = !disabled && mode === "always";

                return (
                  <div
                    className="tools-row"
                    key={name}
                    data-disabled={disabled || undefined}
                  >
                    <div className="tools-row-name">
                      <code>{name}</code>
                      {showAlwaysApprovalBadge && (
                        <span className="tools-approval-indicator">Approval</span>
                      )}
                    </div>

                    <div className="tools-row-controls">
                      {mode === "selected" && (
                        <label
                          className="tools-ask-chip"
                          data-checked={askChecked || undefined}
                          data-disabled={askDisabled || undefined}
                        >
                          <input
                            type="checkbox"
                            aria-label={`Ask before ${name}`}
                            checked={askChecked}
                            disabled={askDisabled}
                            onChange={() => onToggleApprovalTool(name)}
                          />
                          <span>Ask</span>
                        </label>
                      )}

                      <label className="tools-switch">
                        <input
                          type="checkbox"
                          role="switch"
                          aria-label={`Enable ${name}`}
                          checked={!disabled}
                          disabled={switchDisabled}
                          onChange={() => onToggleDisabledTool(name)}
                        />
                        <span aria-hidden="true" />
                      </label>
                    </div>
                  </div>
                );
              })
            )}
          </div>
        </div>

        <p className="tools-footnote">
          Availability also depends on the workspace and connected services.
        </p>
      </section>
    </div>
  );
}
