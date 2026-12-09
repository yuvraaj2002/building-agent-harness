import { useEffect, useId, useRef, useState } from "react";
import { ArrowUp, CornerDownLeft, Folder, Square } from "lucide-react";
import { MODEL_OPTIONS, repoName } from "../config";
import { SLASH_COMMANDS, type SlashCommandName } from "../lib/commands";

interface Props {
  draft: string;
  setDraft: (value: string) => void;
  onSend: () => void;
  onCommand: (name: SlashCommandName) => void;
  onDisconnect: () => void;
  busy: boolean;
  disabled: boolean;
  model: string;
  repo: string;
  inputRef: React.RefObject<HTMLTextAreaElement | null>;
}
export function Composer({
  draft,
  setDraft,
  onSend,
  onCommand,
  onDisconnect,
  busy,
  disabled,
  model,
  repo,
  inputRef,
}: Props) {
  const composing = useRef(false);
  const listId = useId();
  const [focused, setFocused] = useState(false);
  const [dismissed, setDismissed] = useState(false);
  const [selected, setSelected] = useState(0);
  const query = draft.trimStart().toLowerCase();
  const matches = SLASH_COMMANDS.filter((command) => command.name.startsWith(query));
  const showCommands = focused && !dismissed && !busy && !disabled && /^\/\S*$/.test(query);
  const activeIndex = Math.min(selected, Math.max(0, matches.length - 1));
  const chooseCommand = (name: SlashCommandName) => {
    setDismissed(true);
    onCommand(name);
  };
  useEffect(() => {
    const input = inputRef.current;
    if (input) {
      input.style.height = "auto";
      input.style.height = `${Math.min(input.scrollHeight, 180)}px`;
    }
  }, [draft, inputRef]);
  return (
    <div className="composer-wrap">
      {showCommands && (
        <div className="slash-command-menu">
          <div className="slash-command-heading">Commands <span>↑ ↓ to select · Enter to run · Esc to dismiss</span></div>
          <div id={listId} role="listbox" aria-label="Slash commands">
            {matches.map((command, index) => (
              <button key={command.name} id={`${listId}-${index}`} type="button" role="option"
                aria-selected={index === activeIndex}
                className={`slash-command-option ${index === activeIndex ? "active" : ""}`}
                onMouseDown={(event) => event.preventDefault()}
                onMouseEnter={() => setSelected(index)}
                onClick={() => chooseCommand(command.name)}>
                <strong>{command.name}</strong><span>{command.description}</span>
              </button>
            ))}
            {!matches.length && <p className="slash-command-empty" role="status">No matching commands</p>}
          </div>
        </div>
      )}
      <form
        className="composer"
        onSubmit={(e) => {
          e.preventDefault();
          if (busy || disabled || !draft.trim()) return;
          if (!dismissed && /^\/\S*$/.test(query) && matches.length) {
            chooseCommand(matches[activeIndex].name);
          } else {
            onSend();
          }
        }}
      >
        <textarea
          ref={inputRef}
          aria-label="Message Harness"
          placeholder="Ask about your code, or type / for commands…"
          rows={2}
          value={draft}
          disabled={disabled}
          aria-autocomplete="list"
          aria-controls={showCommands ? listId : undefined}
          aria-activedescendant={showCommands && matches.length ? `${listId}-${activeIndex}` : undefined}
          onFocus={() => setFocused(true)}
          onBlur={() => setFocused(false)}
          onChange={(e) => { setDraft(e.target.value); setSelected(0); setDismissed(false); }}
          onCompositionStart={() => {
            composing.current = true;
          }}
          onCompositionEnd={() => {
            composing.current = false;
          }}
          onKeyDown={(e) => {
            if (composing.current || e.nativeEvent.isComposing) return;
            if (showCommands) {
              if (e.key === "Escape") {
                e.preventDefault();
                e.stopPropagation();
                setDismissed(true);
                return;
              }
              if (matches.length && (e.key === "ArrowDown" || e.key === "ArrowUp")) {
                e.preventDefault();
                setSelected((activeIndex + (e.key === "ArrowDown" ? 1 : -1) + matches.length) % matches.length);
                return;
              }
              if (matches.length && e.key === "Enter" && !e.shiftKey) {
                e.preventDefault();
                chooseCommand(matches[activeIndex].name);
                return;
              }
              if (matches.length && e.key === "Tab" && !e.shiftKey) {
                e.preventDefault();
                setDraft(matches[activeIndex].name);
                setDismissed(true);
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
              if (!busy && !disabled && draft.trim()) onSend();
            }
          }}
        />
        <div className="composer-toolbar">
          <div className="composer-options">
            <div className="model-current" aria-label={`Current model: ${model}`} title={model}>
              <span className="model-dot" />
              <span className="model-picker-label">
                {MODEL_OPTIONS.find((option) => option.id === model)?.label ?? model}
              </span>
            </div>
            <span className="toolbar-divider" />
            <span className="workspace-tag">
              <Folder size={13} />
              {repoName(repo)}
            </span>
          </div>
          <div className="composer-actions">
            {busy ? (
              <button
                type="button"
                className="send-button stop-button"
                onClick={onDisconnect}
                aria-label="Disconnect stream"
                title="Disconnect stream; server continues until its deadline"
              >
                <Square size={13} fill="currentColor" />
              </button>
            ) : (
              <button
                type="submit"
                className="send-button"
                aria-label="Send message"
                disabled={disabled || !draft.trim()}
              >
                <ArrowUp size={18} strokeWidth={2.4} />
              </button>
            )}
          </div>
        </div>
      </form>
      <div className="composer-footnote">
        <span className="composer-command-hint">/context for context usage</span>
        <span className="composer-shortcuts">
          <CornerDownLeft size={11} />
          to send <span className="footnote-dot">·</span> shift + enter for a
          new line
        </span>
      </div>
    </div>
  );
}
