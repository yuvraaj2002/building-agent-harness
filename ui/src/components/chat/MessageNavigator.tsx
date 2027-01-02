import { useEffect, useId, useRef, useState } from "react";
import type { Message } from "../../types";

function excerpt(text: string, limit: number) {
  const compact = text.trim().replace(/\s+/g, " ");
  return compact.length > limit ? compact.slice(0, limit).trimEnd() + "…" : compact;
}

function formatMessageTime(timestamp: number) {
  if (!Number.isFinite(timestamp)) return "";
  return new Intl.DateTimeFormat(undefined, {
    hour: "numeric",
    minute: "2-digit",
  }).format(timestamp);
}

export function MessageNavigator({ messages, responses, activeId, onJump }: {
  messages: Message[];
  responses: Record<string, string>;
  activeId?: string;
  onJump: (id: string) => void;
}) {
  const rail = useRef<HTMLDivElement>(null);
  const closeTimer = useRef<number | undefined>(undefined);
  const frame = useRef(0);
  const pointerY = useRef<number | undefined>(undefined);
  const waveMarkers = useRef<HTMLElement[]>([]);
  const previewId = useId();
  const [preview, setPreview] = useState<{ id: string; top: number }>();
  const previewIndex = messages.findIndex(message => message.id === preview?.id);
  const previewMessage = messages[previewIndex];
  const previewTime = previewMessage ? formatMessageTime(previewMessage.created_at) : "";

  useEffect(() => {
    const list = rail.current;
    const marker = list?.querySelector('[aria-current="location"]');
    if (!list || !marker) return;
    const viewport = list.getBoundingClientRect();
    const bounds = marker.getBoundingClientRect();
    if (bounds.top < viewport.top) list.scrollTop += bounds.top - viewport.top;
    if (bounds.bottom > viewport.bottom) list.scrollTop += bounds.bottom - viewport.bottom;
  }, [activeId]);

  useEffect(() => () => {
    window.clearTimeout(closeTimer.current);
    cancelAnimationFrame(frame.current);
  }, []);

  function keepPreview() {
    window.clearTimeout(closeTimer.current);
  }

  function closePreviewSoon() {
    keepPreview();
    closeTimer.current = window.setTimeout(() => setPreview(undefined), 180);
  }

  function showPreview(id: string, button: HTMLButtonElement) {
    keepPreview();
    const viewport = rail.current?.getBoundingClientRect();
    if (!viewport) return;
    const top = button.getBoundingClientRect().top - viewport.top - 24;
    setPreview({ id, top: Math.max(0, Math.min(top, viewport.height - 188)) });
  }

  function updateWave() {
    frame.current = 0;
    const list = rail.current;
    if (!list) return;
    for (const marker of waveMarkers.current) marker.style.removeProperty("--wave");
    waveMarkers.current = [];
    const y = pointerY.current;
    const first = list.firstElementChild as HTMLElement | null;
    if (y == null || !first) return;
    const height = first.offsetHeight;
    if (!height) return;
    const top = list.getBoundingClientRect().top - list.scrollTop;
    const center = Math.floor((y - top) / height);
    const radius = Math.ceil(130 / height);
    for (let index = Math.max(0, center - radius); index <= Math.min(list.children.length - 1, center + radius); index++) {
      const marker = list.children[index] as HTMLElement;
      const distance = Math.abs(top + (index + .5) * height - y);
      marker.style.setProperty("--wave", String(Math.exp(-Math.pow(distance / 43, 2))));
      waveMarkers.current.push(marker);
    }
  }

  function waveAt(y?: number) {
    pointerY.current = y;
    if (!frame.current) frame.current = requestAnimationFrame(updateWave);
  }


  return (
    <nav className="message-navigator" aria-label="Your messages"
      onPointerLeave={() => { waveAt(); closePreviewSoon(); }}
      onKeyDown={event => {
        if (event.key === "Escape" && preview) {
          event.stopPropagation();
          (rail.current?.children[previewIndex] as HTMLElement | undefined)?.focus();
          setPreview(undefined);
        }
      }}
      onBlur={event => {
        if (!event.currentTarget.contains(event.relatedTarget as Node | null)) setPreview(undefined);
      }}>
      <div className="message-navigator-list" ref={rail}
        onPointerMove={event => { if (event.pointerType !== "touch") waveAt(event.clientY); }}
        onPointerLeave={() => waveAt()}
        onScroll={() => {
          waveAt(pointerY.current);
          const focused = document.activeElement;
          if (preview && focused instanceof HTMLButtonElement
            && focused.dataset.messageId === preview.id && focused.matches(":focus-visible")) {
            showPreview(preview.id, focused);
          } else setPreview(undefined);
        }}>
        {messages.map((message, index) => (
          <button key={message.id} type="button" className="message-navigator-marker"
            data-message-id={message.id}
            tabIndex={activeId === message.id ? 0 : -1}
            aria-label={`Jump to message ${index + 1}`}
            aria-current={activeId === message.id ? "location" : undefined}
            aria-describedby={previewMessage?.id === message.id ? previewId : undefined}
            onPointerEnter={event => {
              if (event.pointerType !== "touch") showPreview(message.id, event.currentTarget);
            }}
            onFocus={event => showPreview(message.id, event.currentTarget)}
            onClick={() => { setPreview(undefined); onJump(message.id); }}
            onKeyDown={event => {
              if (event.key === "Escape") { setPreview(undefined); return; }
              const next = event.key === "ArrowUp" ? index - 1
                : event.key === "ArrowDown" ? index + 1
                : event.key === "Home" ? 0
                : event.key === "End" ? messages.length - 1 : undefined;
              if (next === undefined) return;
              event.preventDefault();
              const button = rail.current?.children[next];
              if (button instanceof HTMLButtonElement) button.focus();
            }}>
            <span aria-hidden="true" />
          </button>
        ))}
      </div>
      {preview && previewMessage && (
        <div className="message-navigator-preview" style={{ top: preview.top }}
          onPointerEnter={keepPreview} onPointerLeave={closePreviewSoon}>
          <div id={previewId} className="message-preview-content">
            <strong>{excerpt(previewMessage.content, 100)}</strong>
            {responses[previewMessage.id] && <span>{excerpt(responses[previewMessage.id], 160)}</span>}
            <div className="message-preview-meta">
              <span>{previewIndex + 1} of {messages.length}</span>
              {previewTime && (
                <time dateTime={new Date(previewMessage.created_at).toISOString()}>
                  {previewTime}
                </time>
              )}
            </div>
          </div>
        </div>
      )}
    </nav>
  );
}
