import { useEffect, useId, useRef, useState } from "react";
import type { Message } from "../types";

export function MessageNavigator({ messages, activeId, onJump }: {
  messages: Message[];
  activeId?: string;
  onJump: (id: string) => void;
}) {
  const rail = useRef<HTMLDivElement>(null);
  const tooltipId = useId();
  const [preview, setPreview] = useState<{ id: string; top: number }>();
  const previewMessage = messages.find((message) => message.id === preview?.id);
  const previewText = previewMessage?.content.trim().replace(/\s+/g, " ") ?? "";

  useEffect(() => {
    const list = rail.current;
    const marker = list?.querySelector('[aria-current="location"]');
    if (!list || !marker) return;
    const viewport = list.getBoundingClientRect();
    const bounds = marker.getBoundingClientRect();
    if (bounds.top < viewport.top) list.scrollTop += bounds.top - viewport.top;
    if (bounds.bottom > viewport.bottom) list.scrollTop += bounds.bottom - viewport.bottom;
  }, [activeId]);

  function showPreview(id: string, button: HTMLButtonElement) {
    const viewport = rail.current?.getBoundingClientRect();
    if (!viewport) return;
    const top = button.getBoundingClientRect().top - viewport.top - 12;
    setPreview({ id, top: Math.max(0, Math.min(top, viewport.height - 92)) });
  }

  return (
    <nav className="message-navigator" aria-label="Your messages">
      <div className="message-navigator-list" ref={rail} onScroll={() => {
        const focused = document.activeElement;
        if (preview && focused instanceof HTMLButtonElement
          && focused.dataset.messageId === preview.id && focused.matches(":focus-visible")) {
          showPreview(preview.id, focused);
        } else {
          setPreview(undefined);
        }
      }}>
        {messages.map((message, index) => (
          <button
            key={message.id}
            type="button"
            className="message-navigator-marker"
            data-message-id={message.id}
            tabIndex={activeId === message.id ? 0 : -1}
            aria-label={`Jump to message ${index + 1}`}
            aria-current={activeId === message.id ? "location" : undefined}
            aria-describedby={previewMessage?.id === message.id ? tooltipId : undefined}
            onPointerEnter={(event) => {
              if (event.pointerType !== "touch") showPreview(message.id, event.currentTarget);
            }}
            onPointerLeave={(event) => {
              if (!event.currentTarget.matches(":focus-visible")) setPreview(undefined);
            }}
            onFocus={(event) => showPreview(message.id, event.currentTarget)}
            onBlur={() => setPreview(undefined)}
            onClick={() => {
              setPreview(undefined);
              onJump(message.id);
            }}
            onKeyDown={(event) => {
              const next = event.key === "ArrowUp" ? index - 1
                : event.key === "ArrowDown" ? index + 1
                : event.key === "Home" ? 0
                : event.key === "End" ? messages.length - 1
                : undefined;
              if (event.key === "Escape" && previewMessage) {
                event.stopPropagation();
                setPreview(undefined);
              }
              if (next === undefined) return;
              event.preventDefault();
              const button = rail.current?.children[next];
              if (button instanceof HTMLButtonElement) {
                button.focus();
                showPreview(messages[next].id, button);
              }
            }}
          >
            <span aria-hidden="true" />
          </button>
        ))}
      </div>
      {preview && previewMessage && (
        <div id={tooltipId} role="tooltip" className="message-navigator-preview" style={{ top: preview.top }}>
          {previewText.length > 240 ? `${previewText.slice(0, 240)}…` : previewText}
        </div>
      )}
    </nav>
  );
}
