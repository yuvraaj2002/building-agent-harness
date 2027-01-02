import { useEffect, useId, useLayoutEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import {
  ArrowUp, Bot, ChevronDown, CornerUpRight, Cpu, Eraser, Folder, Gauge, Minimize2, Pencil, Search,
  Sparkles, Square, Trash2, UserRound, X,
} from "lucide-react";
import { listSkills, searchWorkspacePaths, type SkillSummary } from "../../api/client";
import type { ModelCatalog } from "../../config";
import { SLASH_COMMANDS, type SlashCommandName } from "../../lib/commands";
import type { ContextSnapshot } from "../../types";
import { pathIconSource } from "../workspace/pathIconSource";
import { WorkspacePathIcon } from "../workspace/WorkspacePathIcon";
import { ModelPicker, ProviderLogo } from "./ModelPicker";

const WORKSPACE_SEARCH_DEBOUNCE_MS = 120;
const MAX_SELECTED_SKILLS = 3;
type SkillScopeFilter = "all" | SkillSummary["scope"];
type SkillSourceFilter = "all" | SkillSummary["source"];
const SKILL_SCOPES: { value: SkillScopeFilter; label: string }[] = [
  { value: "all", label: "All scopes" },
  { value: "user", label: "User" },
  { value: "workspace", label: "Workspace" },
];
const SKILL_SOURCES: { value: SkillSourceFilter; label: string }[] = [
  { value: "all", label: "All sources" },
  { value: "agents", label: "Agents" },
  { value: "claude", label: "Claude" },
  { value: "codex", label: "Codex" },
];

const COMMAND_ICONS: Record<SlashCommandName, typeof Gauge> = {
  "/context": Gauge,
  "/compact": Minimize2,
  "/clear": Eraser,
  "/model": Cpu,
};

function SkillFilter<T extends string>({ value, onChange, options, label }: {
  value: T; onChange: (value: T) => void; options: { value: T; label: string }[]; label: string;
}) {
  const [open, setOpen] = useState(false);
  const [highlight, setHighlight] = useState(0);
  const container = useRef<HTMLDivElement>(null);
  const trigger = useRef<HTMLButtonElement>(null);
  const listId = useId();
  const selected = options.findIndex((item) => item.value === value);
  const openMenu = () => {
    setHighlight(selected);
    setOpen(true);
  };
  const select = (index: number) => {
    onChange(options[index].value);
    setOpen(false);
    trigger.current?.focus();
  };
  useEffect(() => {
    if (!open) return;
    const close = (event: PointerEvent) => {
      if (!container.current?.contains(event.target as Node)) setOpen(false);
    };
    window.addEventListener("pointerdown", close);
    return () => window.removeEventListener("pointerdown", close);
  }, [open]);
  return (
    <div className="skill-filter" ref={container}
      onBlur={(event) => {
        if (!event.currentTarget.contains(event.relatedTarget as Node | null)) setOpen(false);
      }}>
      <button type="button" ref={trigger} className="skill-filter-trigger" role="combobox"
        aria-label={label} aria-expanded={open} aria-controls={open ? listId : undefined}
        aria-activedescendant={open ? `${listId}-${highlight}` : undefined}
        onMouseDown={(event) => event.preventDefault()}
        onClick={() => {
          trigger.current?.focus();
          if (open) setOpen(false);
          else openMenu();
        }}
        onKeyDown={(event) => {
          if (event.key === "Escape" && open) {
            event.preventDefault();
            event.stopPropagation();
            setOpen(false);
          } else if (event.key === "ArrowDown" || event.key === "ArrowUp") {
            event.preventDefault();
            event.stopPropagation();
            if (!open) openMenu();
            else setHighlight((index) => (index + (event.key === "ArrowDown" ? 1 : -1) + options.length) % options.length);
          } else if (event.key === "Enter" || event.key === " ") {
            event.preventDefault();
            event.stopPropagation();
            if (open) select(highlight);
            else openMenu();
          }
        }}>
        {options[selected].label}<ChevronDown size={14} aria-hidden="true" />
      </button>
      {open && (
        <div className="skill-filter-menu" id={listId} role="listbox" aria-label={label}>
          {options.map((item, index) => (
            <button type="button" role="option" key={item.value} id={`${listId}-${index}`}
              aria-selected={value === item.value} tabIndex={-1}
              className={highlight === index ? "highlighted" : undefined}
              onMouseDown={(event) => event.preventDefault()}
              onMouseEnter={() => setHighlight(index)} onClick={() => select(index)}>
              {item.label}<span aria-hidden="true">{value === item.value ? "✓" : ""}</span>
            </button>
          ))}
        </div>
      )}
    </div>
  );
}

function caretOffset(editor: HTMLElement) {
  const selection = window.getSelection();
  if (!selection?.rangeCount || !editor.contains(selection.anchorNode)) return 0;
  const range = selection.getRangeAt(0).cloneRange();
  range.collapse(true);
  range.setStart(editor, 0);
  return range.toString().length;
}

// Keep the serialized @path as the text so editing offsets and copied text match the draft.
function insertReference(editor: HTMLElement, start: number, end: number, path: string, reference: string) {
  editor.normalize();
  const walker = document.createTreeWalker(editor, NodeFilter.SHOW_TEXT);
  let offset = 0;
  while (walker.nextNode()) {
    const node = walker.currentNode as Text;
    if (offset <= start && offset + node.length >= end) {
      const range = document.createRange();
      range.setStart(node, start - offset);
      range.setEnd(node, end - offset);
      range.deleteContents();
      const token = document.createElement("span");
      token.contentEditable = "false";
      token.className = "composer-reference";
      token.title = path;
      token.dataset.label = path.split("/").filter(Boolean).at(-1) ?? path;
      token.style.backgroundImage = 'url("' + pathIconSource(path) + '")';
      token.textContent = reference;
      range.insertNode(token);
      const tail = token.nextSibling as Text;
      if (!/^\s/.test(tail.data)) tail.insertData(0, " ");
      window.getSelection()?.collapse(tail, 1);
      return;
    }
    offset += node.length;
  }
}

interface Props {
  sessionId?: string;
  draft: string;
  setDraft: (value: string) => void;
  onSend: (skillNames?: string[]) => void;
  onCommand: (name: SlashCommandName) => void;
  onDisconnect?: () => void;
  busy: boolean;
  canSteer: boolean;
  pendingSteer?: {
    text: string;
    status: string;
    active: boolean;
    onEdit?: () => void;
    onDelete?: () => void;
    edit?: { value: string; onChange: (value: string) => void; onCancel: () => void; onSave: () => void };
  };
  disabled: boolean;
  model: string;
  context?: ContextSnapshot | null;
  onContextClick?: () => void;
  onModelClick?: () => void;
  modelPickerOpen?: boolean;
  modelProvider?: string;
  modelCatalog?: ModelCatalog;
  onModelSelect?: (model: string, provider: string) => Promise<boolean>;
  onModelClose?: () => void;
  inputRef: React.RefObject<HTMLDivElement | null>;
}
export function Composer({
  sessionId,
  draft,
  setDraft,
  onSend,
  onCommand,
  onDisconnect,
  busy,
  canSteer,
  pendingSteer,
  disabled,
  model,
  context,
  onContextClick,
  onModelClick,
  modelPickerOpen = false,
  modelProvider,
  modelCatalog,
  onModelSelect,
  onModelClose,
  inputRef,
}: Props) {
  const composing = useRef(false);
  const listId = useId();
  const skillPickerRef = useRef<HTMLDivElement>(null);
  const skillSearchRef = useRef<HTMLInputElement>(null);
  const [skillPickerPosition, setSkillPickerPosition] = useState<{
    left: number; top?: number; bottom?: number; width: number; maxHeight: number;
  }>();
  const [focused, setFocused] = useState(false);
  const [dismissed, setDismissed] = useState(false);
  const [selected, setSelected] = useState(0);
  const [skillScope, setSkillScope] = useState<SkillScopeFilter>("all");
  const [skillSource, setSkillSource] = useState<SkillSourceFilter>("all");
  const resetSkillFilters = () => {
    setSkillScope("all");
    setSkillSource("all");
  };
  const [skillNames, setSkillNames] = useState<string[]>([]);
  const [catalogResult, setCatalogResult] = useState<{
    sessionId: string;
    skills: SkillSummary[] | null;
  } | null>(null);
  const currentCatalog = catalogResult?.sessionId === sessionId ? catalogResult : null;
  const catalog = currentCatalog?.skills ?? null;
  const catalogError = currentCatalog !== null && currentCatalog.skills === null;
  const [caret, setCaret] = useState(0);
  const [pathResult, setPathResult] = useState<{
    sessionId: string;
    query: string;
    paths: string[];
    error?: boolean;
  }>();
  const query = draft.trimStart().toLowerCase();
  const skillMention = draft.slice(0, caret).match(/(?:^|\s)\$([^\s$]*)$/);
  const skillMode = Boolean(skillMention);
  const skillQuery = skillMention?.[1] ?? "";
  const mention = draft.slice(0, caret).match(/(?:^|\s)@(?:"([^"\n]*)|([^"\s]*))$/);
  const pathInput = mention?.[1] ?? mention?.[2] ?? "";
  const pathQuery = pathInput.trim();
  const fileMode = Boolean(sessionId && mention);
  const currentPaths = pathResult?.sessionId === sessionId && pathResult?.query === pathQuery
    ? pathResult
    : undefined;
  const filePaths = currentPaths?.paths ?? [];
  const slashMatches = SLASH_COMMANDS.filter((command) => command.name.startsWith(query));
  const availableSourceOptions = SKILL_SOURCES.filter(
    (option) => option.value === "all" || !catalog || catalog.some((skill) => skill.source === option.value),
  );
  const effectiveSkillSource = availableSourceOptions.some((option) => option.value === skillSource)
    ? skillSource
    : "all";
  const matches = fileMode
    ? filePaths.map((path) => ({ name: path, description: "" }))
    : skillMode
      ? (catalog ?? []).filter((skill) =>
          (skill.name.toLowerCase().includes(skillQuery.toLowerCase()) ||
            skill.description.toLowerCase().includes(skillQuery.toLowerCase())) &&
          (skillScope === "all" || skill.scope === skillScope) &&
          (effectiveSkillSource === "all" || skill.source === effectiveSkillSource))
      : slashMatches;
  const pickerActive = !dismissed && !busy && !disabled && (fileMode || skillMode || /^\/\S*$/.test(query));
  const showPicker = focused && pickerActive;
  const showSkills = showPicker && skillMode;
  useLayoutEffect(() => {
    if (!showSkills) return;
    const anchor = inputRef.current?.closest(".composer");
    if (!anchor) return;
    const update = () => {
      const rect = anchor.getBoundingClientRect();
      const margin = 12;
      const gap = 8;
      const above = Math.max(0, rect.top - gap - margin);
      const below = Math.max(0, window.innerHeight - rect.bottom - gap - margin);
      const useAbove = above >= Math.min(300, below);
      const maxHeight = Math.min(480, useAbove ? above : below);
      setSkillPickerPosition({
        left: Math.max(margin, rect.left),
        width: Math.max(0, Math.min(rect.width, window.innerWidth - Math.max(margin, rect.left) - margin)),
        ...(useAbove ? { bottom: window.innerHeight - rect.top + gap } : { top: rect.bottom + gap }),
        maxHeight,
      });
    };
    update();
    const observer = new ResizeObserver(update);
    observer.observe(anchor);
    window.addEventListener("resize", update);
    window.addEventListener("scroll", update, true);
    return () => {
      observer.disconnect();
      window.removeEventListener("resize", update);
      window.removeEventListener("scroll", update, true);
    };
  }, [showSkills, inputRef]);
  const showFiles = showPicker && fileMode;
  const pickerLabel = fileMode ? "Workspace paths" : skillMode ? "Skills" : "Commands";
  const activeIndex = Math.min(selected, Math.max(0, matches.length - 1));
  const modelLabel = model;
  const contextTitle = context
    ? `Context: ${Math.round(context.occupancy_percent)}% of ${context.context_window.toLocaleString()} tokens used — view details`
    : "Session context";
  const chooseMatch = (index: number) => {
    resetSkillFilters();
    setDismissed(true);
    if (fileMode && mention) {
      const path = filePaths[index];
      const start = (mention.index ?? 0) + (mention[0].startsWith("@") ? 0 : 1);
      const rest = draft.slice(caret);
      const suffix = mention[1] === undefined ? rest.replace(/^\S*/, "") : rest.replace(/^[^"\n]*"?/, "");
      const reference = /[\s"\\]/.test(path) ? "@" + JSON.stringify(path) : "@" + path;
      const editor = inputRef.current;
      if (!editor) return;
      insertReference(editor, start, draft.length - suffix.length, path, reference);
      setCaret(caretOffset(editor));
      setDraft(editor.textContent ?? "");
    } else if (skillMode) {
      const name = matches[index].name;
      if (!skillNames.includes(name) && skillNames.length >= MAX_SELECTED_SKILLS) return;
      setSkillNames((current) => current.includes(name) ? current.filter((item) => item !== name) : [...current, name]);
      const start = (skillMention?.index ?? 0) + (skillMention?.[0].startsWith("$") ? 0 : 1);
      setDraft(draft.slice(0, start) + draft.slice(caret));
      inputRef.current?.focus();
    } else {
      onCommand(slashMatches[index].name);
    }
  };
  const submitDisabled = disabled || !draft.trim() || (busy && (!canSteer || Boolean(pendingSteer)));
  const submit = () => {
    if (submitDisabled) return;
    if (pickerActive && matches.length) {
      chooseMatch(activeIndex);
    } else if (!pickerActive || (!skillMode && !fileMode)) {
      onSend(skillNames.length ? skillNames : undefined);
      setSkillNames([]);
    }
  };
  useEffect(() => {
    if (!showSkills || !sessionId) return;
    const controller = new AbortController();
    listSkills(sessionId, controller.signal).then(
      (skills) => {
        if (controller.signal.aborted) return;
        setCatalogResult({ sessionId, skills });
      },
      () => {
        if (controller.signal.aborted) return;
        setCatalogResult({ sessionId, skills: null });
      },
    );
    return () => controller.abort();
  }, [showSkills, sessionId]);
  useEffect(() => {
    const needle = pathInput.trim();
    if (!showFiles || !sessionId) return;
    const controller = new AbortController();
    const timer = window.setTimeout(() => {
      void searchWorkspacePaths(sessionId, needle, controller.signal, {
        limit: 10,
        includeDirectories: true,
      }).then(
        (paths) => {
          if (!controller.signal.aborted) setPathResult({ sessionId, query: needle, paths });
        },
        () => {
          if (!controller.signal.aborted) {
            setPathResult({ sessionId, query: needle, paths: [], error: true });
          }
        },
      );
    }, needle ? WORKSPACE_SEARCH_DEBOUNCE_MS : 0);
    return () => {
      window.clearTimeout(timer);
      controller.abort();
    };
  }, [showFiles, sessionId, pathInput]);
  useLayoutEffect(() => {
    const editor = inputRef.current;
    if (!editor || editor.textContent === draft) return;
    editor.textContent = draft;
    if (document.activeElement === editor) {
      window.getSelection()?.collapse(editor, editor.childNodes.length);
    }
  }, [draft, inputRef]);

  useEffect(() => {
    const editor = inputRef.current;
    const syncCaret = () => {
      if (editor && document.activeElement === editor) setCaret(caretOffset(editor));
    };
    document.addEventListener("selectionchange", syncCaret);
    return () => document.removeEventListener("selectionchange", syncCaret);
  }, [inputRef]);

  const picker = showPicker && (
        <div className={`slash-command-menu${showSkills ? " skill-picker" : ""}`} ref={skillPickerRef}
          style={showSkills ? {
            position: "fixed", top: "auto", bottom: "auto", right: "auto",
            ...skillPickerPosition, zIndex: 1000,
            visibility: skillPickerPosition ? "visible" : "hidden",
          } : undefined}
          onBlurCapture={(event) => {
            if (showSkills && !event.currentTarget.contains(event.relatedTarget as Node | null)
              && event.relatedTarget !== inputRef.current) {
              setFocused(false);
              resetSkillFilters();
            }
          }}
          onKeyDown={(event) => {
            if (!showSkills) return;
            if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === "k") {
              event.preventDefault();
              event.stopPropagation();
              skillSearchRef.current?.focus();
            } else if (event.key === "Escape") {
              event.preventDefault();
              event.stopPropagation();
              resetSkillFilters();
              setDismissed(true);
              if (skillMention) {
                const start = (skillMention.index ?? 0) + (skillMention[0].startsWith("$") ? 0 : 1);
                setDraft(draft.slice(0, start) + draft.slice(caret));
              }
              inputRef.current?.focus();
            } else if (event.target === skillSearchRef.current && matches.length) {
              if (event.key === "ArrowDown" || event.key === "ArrowUp") {
                event.preventDefault();
                const next = (activeIndex + (event.key === "ArrowDown" ? 1 : -1) + matches.length) % matches.length;
                setSelected(next);
                document.getElementById(`${listId}-${next}`)?.scrollIntoView({ block: "nearest" });
              } else if (event.key === "Enter") {
                event.preventDefault();
                chooseMatch(activeIndex);
              }
            }
          }}>
          {showSkills ? (
            <>
              <div className="skill-picker-header">
                <span className="palette-eyebrow">Skills</span>
                <span className="skill-count">{skillNames.length} / {MAX_SELECTED_SKILLS}</span>
                <span className="palette-keys" aria-hidden="true">
                  <kbd>↑↓</kbd><kbd>↵</kbd><kbd>esc</kbd>
                </span>
              </div>
              <div className="skill-picker-toolbar">
                <label className="skill-search">
                  <Search size={14} aria-hidden="true" />
                  <input ref={skillSearchRef} aria-label="Search skills" placeholder="Search skills…"
                    value={skillQuery}
                    onChange={(event) => {
                      const start = (skillMention?.index ?? 0) + (skillMention?.[0].startsWith("$") ? 0 : 1);
                      const token = "$" + event.target.value.replace(/[\s$]/g, "");
                      setDraft(draft.slice(0, start) + token + draft.slice(caret));
                      setCaret(start + token.length);
                      setSelected(0);
                    }} />
                </label>
                <div className="skill-filter-group">
                  <SkillFilter label="Filter by scope" options={SKILL_SCOPES} value={skillScope} onChange={(value) => {
                    setSkillScope(value);
                    setSelected(0);
                  }} />
                  {availableSourceOptions.length > 2 && (
                    <SkillFilter label="Filter by source" options={availableSourceOptions} value={effectiveSkillSource} onChange={(value) => {
                      setSkillSource(value);
                      setSelected(0);
                    }} />
                  )}
                </div>
              </div>
            </>
          ) : (
            <div className="slash-command-heading">
              <span className="palette-eyebrow">{pickerLabel}</span>
              {matches.length > 0 && (
                <span className="palette-keys" aria-hidden="true">
                  <kbd>↑↓</kbd><kbd>↵</kbd><kbd>esc</kbd>
                </span>
              )}
            </div>
          )}
          <div id={listId} role="listbox" aria-label={pickerLabel} className={showSkills ? "skill-picker-list" : "slash-command-list"}>
            {matches.map((command, index) => {
              const skill = skillMode && !fileMode ? catalog?.find((item) => item.name === command.name) : undefined;
              const CommandIcon = !fileMode && !skill ? COMMAND_ICONS[command.name as SlashCommandName] : undefined;
              return (
              <button key={command.name} id={`${listId}-${index}`} type="button" role="option"
                tabIndex={-1}
                aria-selected={skill ? skillNames.includes(skill.name) : index === activeIndex}
                aria-disabled={Boolean(skill && skillNames.length >= MAX_SELECTED_SKILLS && !skillNames.includes(skill.name))}
                className={`slash-command-option${fileMode ? " workspace-path-option" : ""}${skill ? " skill-option" : ""}${index === activeIndex ? " active" : ""}`}
                onMouseDown={(event) => event.preventDefault()}
                onMouseEnter={() => setSelected(index)}
                onClick={() => chooseMatch(index)}>
                {fileMode && <WorkspacePathIcon path={command.name} />}
                {skill ? (
                  <>
                    <span className="skill-option-icon" data-source={skill.source} aria-hidden="true">
                      {skill.source === "agents" ? <Bot size={14} className="skill-source-logo" /> :
                        skill.source === "claude" ? <img className="skill-source-logo" src="/providers/claude.svg" alt="" /> :
                          <span className="skill-source-logo skill-source-openai" />}
                    </span>
                    <span className="skill-option-body">
                      <span className="skill-option-heading">
                        <strong>{skill.name}{skillNames.includes(skill.name) && " ✓"}</strong>
                        <span className="skill-option-badges">
                          <small className="skill-badge">
                            {skill.scope === "workspace" ? <Folder size={11} /> : <UserRound size={11} />}
                            {skill.scope === "workspace" ? "Workspace" : "User"}
                          </small>
                          <small className="skill-badge" data-source={skill.source}>
                            {skill.source === "agents" ? "Agents" : skill.source === "claude" ? "Claude" : "Codex"}
                          </small>
                          {skill.shadows && skill.shadows.length > 0 && (
                            <small
                              className="skill-badge"
                              data-shadow="true"
                              title={`Overrides ${skill.shadows.map((s) => `${s.scope}/${s.source}`).join(", ")}`}
                            >
                              {skill.shadows.length === 1
                                ? `Overrides ${skill.shadows[0].scope}/${skill.shadows[0].source}`
                                : `Shadows ${skill.shadows.length}`}
                            </small>
                          )}
                        </span>
                      </span>
                      <span className="skill-option-description">{skill.description}</span>
                    </span>
                  </>
                ) : fileMode ? (
                  <strong className="workspace-path-label">{command.name}</strong>
                ) : (
                  <>
                    {CommandIcon && (
                      <span className="slash-command-icon" aria-hidden="true">
                        <CommandIcon size={14} />
                      </span>
                    )}
                    <strong className="slash-command-name">{command.name}</strong>
                    {command.description && <span className="slash-command-desc">{command.description}</span>}
                    <span className="slash-command-enter" aria-hidden="true">↵</span>
                  </>
                )}
              </button>
              );
            })}
          </div>
          {!matches.length && (
            <p className="slash-command-empty" role="status">
              {fileMode
                ? !currentPaths ? (pathQuery ? "Waiting for matches…" : "Loading files…") :
                  currentPaths.error ? "Could not search workspace paths" :
                  pathQuery ? "No matching files or folders" : "No files or folders found"
                : skillMode
                ? catalogError ? "Could not load skills" : catalog === null ? "Loading skills…" : "No matching skills"
                : "No matching commands"}
            </p>
          )}
        </div>
  );
  return (
    <div className="composer-wrap">
      {showSkills && picker ? createPortal(picker, document.body) : picker}
      {pendingSteer && (
        <div className="pending-steer" data-active={pendingSteer.active} data-editing={Boolean(pendingSteer.edit)}>
          <span className="pending-steer-icon"><CornerUpRight size={15} aria-hidden="true" /></span>
          {pendingSteer.edit ? (
            <label htmlFor={`${listId}-steer-edit`} className="pending-steer-edit-label">Edit steering message</label>
          ) : (
            <span className="pending-steer-content" title={pendingSteer.text}>{pendingSteer.text}</span>
          )}
          <span className="pending-steer-status" role="status">
            {pendingSteer.status}
          </span>
          {pendingSteer.edit ? (
            <form className="pending-steer-edit" onSubmit={(event) => {
              event.preventDefault();
              pendingSteer.edit?.onSave();
            }}>
              <textarea id={`${listId}-steer-edit`} aria-label="Edit pending steering message" rows={3} autoFocus
                value={pendingSteer.edit.value}
                onChange={(event) => pendingSteer.edit?.onChange(event.target.value)} />
              <div className="pending-steer-edit-actions">
                <button type="button" onClick={pendingSteer.edit.onCancel}>Cancel</button>
                <button type="submit" disabled={!pendingSteer.edit.value.trim()}>Save</button>
              </div>
            </form>
          ) : (
            <>
              {pendingSteer.onEdit && <button type="button" aria-label="Edit steering message"
                onClick={pendingSteer.onEdit} title="Edit steering message">
                <Pencil size={15} aria-hidden="true" />
              </button>}
              {pendingSteer.onDelete && <button type="button" aria-label="Delete steering message"
                onClick={pendingSteer.onDelete} title="Delete steering message">
                <Trash2 size={15} aria-hidden="true" />
              </button>}
            </>
          )}
        </div>
      )}
      <form
        className="composer"
        onSubmit={(e) => {
          e.preventDefault();
          submit();
        }}
      >
        {skillNames.length > 0 && (
          <div className="composer-shelf" aria-label="Selected skills">
            {skillNames.map((skillName) => (
              <button key={skillName} type="button" className="composer-skill" aria-label={`Remove skill ${skillName}`}
                title={skillName} onClick={() => setSkillNames((current) => current.filter((name) => name !== skillName))}>
                <Sparkles size={13} aria-hidden="true" /><span>{skillName}</span><X size={12} aria-hidden="true" />
              </button>
            ))}

          </div>
        )}
        <div
          className="composer-input"
          role="textbox"
          aria-multiline="true"
          ref={inputRef}
          aria-label="Message Vire"
          data-placeholder={canSteer ? "Steer this run" : "Message or run a task, / commands, @ files or $ skills"}
          contentEditable={disabled ? false : "plaintext-only"}
          aria-disabled={disabled}
          aria-autocomplete="list"
          aria-controls={showPicker ? listId : undefined}
          aria-activedescendant={showPicker && matches.length ? `${listId}-${activeIndex}` : undefined}
          onFocus={(e) => {
            setFocused(true);
            setCaret(caretOffset(e.currentTarget));
          }}
          onBlur={(event) => {
            if (!skillPickerRef.current?.contains(event.relatedTarget as Node | null)) {
              setFocused(false);
              resetSkillFilters();
            }
          }}
          onInput={(e) => {
            if (!skillMode) resetSkillFilters();
            const editor = e.currentTarget;
            const text = editor.textContent ?? "";
            if (!text) editor.replaceChildren();
            setDraft(text);
            setCaret(caretOffset(editor));
            setSelected(0);
            setDismissed(false);
          }}
          onCompositionStart={() => {
            composing.current = true;
          }}
          onCompositionEnd={() => {
            composing.current = false;
          }}
          onKeyDown={(e) => {
            if (composing.current || e.nativeEvent.isComposing) return;
            if (showSkills && (e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
              e.preventDefault();
              e.stopPropagation();
              skillSearchRef.current?.focus();
              return;
            }
            if (showPicker) {
              if (e.key === "Escape") {
                e.preventDefault();
                e.stopPropagation();
                resetSkillFilters();
                setDismissed(true);
                return;
              }
              if (matches.length && (e.key === "ArrowDown" || e.key === "ArrowUp")) {
                e.preventDefault();
                const nextIndex = (activeIndex + (e.key === "ArrowDown" ? 1 : -1) + matches.length) % matches.length;
                setSelected(nextIndex);
                document.getElementById(`${listId}-${nextIndex}`)?.scrollIntoView({ block: "nearest" });
                return;
              }
              if (matches.length && e.key === "Tab" && !e.shiftKey) {
                e.preventDefault();
                if (fileMode || skillMode) chooseMatch(activeIndex);
                else {
                  setDraft(matches[activeIndex].name);
                  resetSkillFilters();
                  setDismissed(true);
                }
                return;
              }
            }
            if (
              e.key === "Enter" &&
              !e.shiftKey &&
              !composing.current &&
              !e.nativeEvent.isComposing
            ) {
              e.preventDefault();
              submit();
            }
          }}
        />
        <div className="composer-toolbar">
          <div className="composer-toolbar-left">
            {onModelClick ? (
              <span className="composer-model-picker">
                <button type="button" className="composer-model" onClick={onModelClick} title={`Change model (${modelLabel})`} aria-expanded={modelPickerOpen}>
                  {modelProvider && <ProviderLogo provider={modelProvider} />}
                  <span>{modelLabel}</span>
                  <ChevronDown size={13} aria-hidden="true" />
                </button>
                {modelPickerOpen && modelCatalog && modelProvider && onModelSelect && onModelClose && (
                  <ModelPicker model={model} provider={modelProvider} catalog={modelCatalog}
                    onSelect={onModelSelect} onClose={onModelClose} />
                )}
              </span>
            ) : (
              <span className="model-current" title={model}>
                {modelProvider && <ProviderLogo provider={modelProvider} />}
                <span>{modelLabel}</span>
              </span>
            )}
          </div>
          <div className="composer-actions">
            {onContextClick && (
              <button type="button" className="composer-context-meter" onClick={onContextClick}
                title={contextTitle} aria-label={contextTitle}>
                <span className="context-ring" data-level={!context ? "unknown" : context.occupancy_percent >= 90 ? "critical" : context.occupancy_percent >= 75 ? "warning" : "ok"}
                  style={{ "--context-progress": `${context ? Math.max(0, Math.min(100, context.occupancy_percent)) : 0}%` } as React.CSSProperties}
                  aria-hidden="true" />
                <span>{context ? `${Math.round(context.occupancy_percent)}%` : "Context"}</span>
              </button>
            )}
            {busy && onDisconnect && (
              <button
                type="button"
                className="send-button stop-button"
                onClick={onDisconnect}
                aria-label="Disconnect stream"
                title="Disconnect stream; server continues until its deadline"
              >
                <Square size={13} fill="currentColor" />
              </button>
            )}
            {(!busy || canSteer) && (
              <button
                type="submit"
                className={canSteer ? "send-button steer-button" : "send-button"}
                aria-label={canSteer ? "Steer" : "Send message"}
                disabled={submitDisabled}
              >
                {canSteer ? <><CornerUpRight size={14} aria-hidden="true" /> Steer</> : <ArrowUp size={18} strokeWidth={2.4} />}
              </button>
            )}
          </div>
        </div>
      </form>
    </div>
  );
}
