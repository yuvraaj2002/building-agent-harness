import { useEffect, useId, useLayoutEffect, useRef, useState } from "react";
import {
  ArrowUp, AtSign, ChevronDown, CornerUpRight, Pencil, Plus, ShieldCheck, Sparkles, Square, Trash2, X,
} from "lucide-react";
import { listSkills, searchWorkspacePaths, type SkillSummary } from "../api/client";
import { MODEL_OPTIONS } from "../config";
import { SLASH_COMMANDS, type SlashCommandName } from "../lib/commands";
import type { ContextSnapshot } from "../types";
import { pathIconSource } from "./pathIconSource";
import { WorkspacePathIcon } from "./WorkspacePathIcon";

const WORKSPACE_SEARCH_DEBOUNCE_MS = 120;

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
  onSend: (skillName?: string) => void;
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
  access?: string;
  accessTitle?: string;
  context?: ContextSnapshot | null;
  onContextClick?: () => void;
  onModelClick?: () => void;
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
  access,
  accessTitle,
  context,
  onContextClick,
  onModelClick,
  inputRef,
}: Props) {
  const composing = useRef(false);
  const listId = useId();
  const addMenuRef = useRef<HTMLDivElement>(null);
  const [focused, setFocused] = useState(false);
  const [addMenuOpen, setAddMenuOpen] = useState(false);
  const [dismissed, setDismissed] = useState(false);
  const [selected, setSelected] = useState(0);
  const [skillName, setSkillName] = useState<string>();
  const [catalog, setCatalog] = useState<SkillSummary[] | null>(null);
  const [catalogError, setCatalogError] = useState(false);
  const [caret, setCaret] = useState(0);
  const [pathResult, setPathResult] = useState<{
    sessionId: string;
    query: string;
    paths: string[];
    error?: boolean;
  }>();
  const query = draft.trimStart().toLowerCase();
  const skillMode = /^\$[\w-]*$/.test(query);
  const mention = draft.slice(0, caret).match(/(?:^|\s)@(?:"([^"\n]*)|([^"\s]*))$/);
  const pathInput = mention?.[1] ?? mention?.[2] ?? "";
  const pathQuery = pathInput.trim();
  const fileMode = Boolean(sessionId && mention);
  const currentPaths = pathResult?.sessionId === sessionId && pathResult?.query === pathQuery
    ? pathResult
    : undefined;
  const filePaths = currentPaths?.paths ?? [];
  const slashMatches = SLASH_COMMANDS.filter((command) => command.name.startsWith(query));
  const matches = fileMode
    ? filePaths.map((path) => ({ name: path, description: "" }))
    : skillMode
      ? (catalog ?? []).filter((skill) => skill.name.startsWith(query.slice(1)))
      : slashMatches;
  const pickerActive = !dismissed && !busy && !disabled && (fileMode || skillMode || /^\/\S*$/.test(query));
  const showPicker = focused && pickerActive;
  const showSkills = showPicker && skillMode;
  const showFiles = showPicker && fileMode;
  const pickerLabel = fileMode ? "Workspace paths" : skillMode ? "Skills" : "Commands";
  const activeIndex = Math.min(selected, Math.max(0, matches.length - 1));
  const modelLabel = MODEL_OPTIONS.find((option) => option.id === model)?.label ?? model;
  const contextLabel = context ? context.used_tokens.toLocaleString() : "Context";
  const contextTitle = context
    ? `Context: ${Math.round(context.occupancy_percent)}% of ${context.context_window.toLocaleString()} tokens used — view details`
    : "Session context";
  const pickSkill = () => {
    setAddMenuOpen(false);
    setSelected(0);
    setDismissed(false);
    setDraft("$");
    inputRef.current?.focus();
  };
  const addFileReference = () => {
    setAddMenuOpen(false);
    setSelected(0);
    setDismissed(false);
    setDraft(draft.trim() ? `${draft.trimEnd()} @` : "@");
    inputRef.current?.focus();
  };
  const chooseMatch = (index: number) => {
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
      setSkillName(matches[index].name);
      setDraft("");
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
      onSend(skillName);
      setSkillName(undefined);
    }
  };
  useEffect(() => {
    if (!showSkills || !sessionId) return;
    const controller = new AbortController();
    listSkills(sessionId, controller.signal).then(
      (skills) => {
        if (controller.signal.aborted) return;
        setCatalog(skills);
        setCatalogError(false);
      },
      () => {
        if (controller.signal.aborted) return;
        setCatalog(null);
        setCatalogError(true);
      },
    );
    return () => controller.abort();
  }, [showSkills, sessionId]);
  useEffect(() => {
    const needle = pathInput.trim();
    if (!showFiles || !sessionId || !needle) return;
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
    }, WORKSPACE_SEARCH_DEBOUNCE_MS);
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

  useEffect(() => {
    if (!addMenuOpen) return;
    const close = () => setAddMenuOpen(false);
    const onPointerDown = (event: PointerEvent) => {
      if (!addMenuRef.current?.contains(event.target as Node)) close();
    };
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key !== "Escape") return;
      event.preventDefault();
      event.stopPropagation();
      close();
    };
    window.addEventListener("pointerdown", onPointerDown);
    window.addEventListener("keydown", onKeyDown, true);
    window.addEventListener("resize", close);
    return () => {
      window.removeEventListener("pointerdown", onPointerDown);
      window.removeEventListener("keydown", onKeyDown, true);
      window.removeEventListener("resize", close);
    };
  }, [addMenuOpen]);

  return (
    <div className="composer-wrap">
      {showPicker && (
        <div className="slash-command-menu">
          <div className="slash-command-heading">
            {pickerLabel}
            {matches.length > 0 && <span>↑ ↓ to navigate · Enter to {fileMode || skillMode ? "select" : "run"} · Esc to dismiss</span>}
          </div>
          <div id={listId} role="listbox" aria-label={pickerLabel}>
            {matches.map((command, index) => (
              <button key={command.name} id={`${listId}-${index}`} type="button" role="option"
                tabIndex={-1}
                aria-selected={index === activeIndex}
                className={`slash-command-option${fileMode ? " workspace-path-option" : ""}${index === activeIndex ? " active" : ""}`}
                onMouseDown={(event) => event.preventDefault()}
                onMouseEnter={() => setSelected(index)}
                onClick={() => chooseMatch(index)}>
                {fileMode && <WorkspacePathIcon path={command.name} />}
                <strong>{command.name}</strong>{command.description && <span>{command.description}</span>}
              </button>
            ))}
          </div>
          {!matches.length && (
            <p className="slash-command-empty" role="status">
              {fileMode
                ? !pathQuery ? "Type a file or folder name" : !currentPaths ? "Waiting for matches…" :
                  currentPaths.error ? "Could not search workspace paths" : "No matching files or folders"
                : skillMode
                ? catalogError ? "Could not load skills" : catalog === null ? "Loading skills…" : "No matching skills"
                : "No matching commands"}
            </p>
          )}
        </div>
      )}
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
        <div
          className="composer-input"
          role="textbox"
          aria-multiline="true"
          ref={inputRef}
          aria-label="Message Harness"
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
          onBlur={() => setFocused(false)}
          onInput={(e) => {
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
            if (showPicker) {
              if (e.key === "Escape") {
                e.preventDefault();
                e.stopPropagation();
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
          <div className="composer-options">
            <div className="composer-add-wrap" ref={addMenuRef}>
              <button
                type="button"
                className="composer-add"
                aria-label="Add to message"
                title="Add to message"
                aria-haspopup="menu"
                aria-expanded={addMenuOpen}
                disabled={disabled}
                onClick={() => setAddMenuOpen((open) => !open)}
              >
                <Plus size={17} />
              </button>
              {addMenuOpen && (
                <div className="composer-add-menu" role="menu" aria-label="Add to message">
                  <button type="button" role="menuitem" onClick={addFileReference}>
                    <AtSign size={14} /> Reference files
                  </button>
                  <button type="button" role="menuitem" onClick={pickSkill}>
                    <Sparkles size={14} /> Use a skill
                  </button>
                </div>
              )}
            </div>
            {access && (
              <span className="composer-access" title={accessTitle}>
                <ShieldCheck size={14} aria-hidden="true" />
                <span>{access}</span>
              </span>
            )}
            {skillName && (
              <button type="button" className="composer-skill" aria-label={`Remove skill ${skillName}`}
                title={skillName} onClick={() => { setSkillName(undefined); inputRef.current?.focus(); }}>
                <Sparkles size={13} aria-hidden="true" />
                <span>{skillName}</span>
                <X size={12} aria-hidden="true" />
              </button>
            )}
          </div>
          <div className="composer-actions">
            {onContextClick && (
              <button
                type="button"
                className="composer-context"
                onClick={onContextClick}
                title={contextTitle}
                aria-label={contextTitle}
              >
                {contextLabel}
              </button>
            )}
            {onModelClick ? (
              <button type="button" className="composer-model" onClick={onModelClick} title="Change model">
                <span>{modelLabel}</span>
                <ChevronDown size={13} aria-hidden="true" />
              </button>
            ) : (
              <span className="model-current" title={model}>{modelLabel}</span>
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
