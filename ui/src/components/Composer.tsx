import { useEffect, useRef } from "react";
import { ArrowUp, CornerDownLeft, Folder, Square, Timer } from "lucide-react";
import { repoName } from "../config";
import type { Session } from "../types";
import { ContextMeter } from "./ContextMeter";
import { ModelPicker } from "./ModelPicker";

interface Props {
  draft: string;
  setDraft: (value: string) => void;
  onSend: () => void;
  onDisconnect: () => void;
  busy: boolean;
  disabled: boolean;
  model: string;
  session?: Session;
  repo: string;
  maxSteps: number;
  maxRunSeconds: number;
  onModelChange: (model: string) => void;
  inputRef: React.RefObject<HTMLTextAreaElement | null>;
}
export function Composer({
  draft,
  setDraft,
  onSend,
  onDisconnect,
  busy,
  disabled,
  model,
  session,
  repo,
  maxSteps,
  maxRunSeconds,
  onModelChange,
  inputRef,
}: Props) {
  const composing = useRef(false);
  useEffect(() => {
    const input = inputRef.current;
    if (input) {
      input.style.height = "auto";
      input.style.height = `${Math.min(input.scrollHeight, 180)}px`;
    }
  }, [draft, inputRef]);
  return (
    <div className="composer-wrap">
      <form
        className="composer"
        onSubmit={(e) => {
          e.preventDefault();
          if (!busy && !disabled && draft.trim()) onSend();
        }}
      >
        <textarea
          ref={inputRef}
          aria-label="Message Harness"
          placeholder="Ask anything about your code…"
          rows={2}
          value={draft}
          disabled={disabled}
          onChange={(e) => setDraft(e.target.value)}
          onCompositionStart={() => {
            composing.current = true;
          }}
          onCompositionEnd={() => {
            composing.current = false;
          }}
          onKeyDown={(e) => {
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
            <ModelPicker
              model={model}
              disabled={disabled || busy}
              onChange={onModelChange}
            />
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
        <span>
          <Timer size={11} />
          {maxSteps} {maxSteps === 1 ? "step" : "steps"} ·{" "}
          {maxRunSeconds < 60
            ? `${maxRunSeconds}s`
            : `${Math.round((maxRunSeconds / 60) * 10) / 10} min`}{" "}
          limit
        </span>
        <ContextMeter session={session} model={model} busy={busy} />
        <span className="composer-shortcuts">
          <CornerDownLeft size={11} />
          to send <span className="footnote-dot">·</span> shift + enter for a
          new line
        </span>
      </div>
    </div>
  );
}
