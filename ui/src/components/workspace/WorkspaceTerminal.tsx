import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import { ArrowLeft, Maximize2, Minimize2, Plus, RotateCw, X } from "lucide-react";
import { Terminal, type ITheme } from "@xterm/xterm";
import { FitAddon } from "@xterm/addon-fit";
import { WebLinksAddon } from "@xterm/addon-web-links";
import "@xterm/xterm/css/xterm.css";
import { terminalWebSocketUrl } from "../../api/client";
import { useTheme, type Theme } from "../../hooks/useTheme";

interface Props {
  sessionId: string;
  onClose: () => void;
  onBack?: () => void;
}

type ConnectionStatus = "connecting" | "connected" | "exited";

interface TerminalTab {
  id: string;
  title: string;
  status: ConnectionStatus;
  reconnectKey: number;
}

interface TerminalInstanceProps {
  sessionId: string;
  terminalId: string;
  reconnectKey: number;
  active: boolean;
  expanded: boolean;
  theme: Theme;
  onStatusChange: (status: ConnectionStatus) => void;
}

const LIGHT_THEME: ITheme = {
  background: "#f7f7f7",
  foreground: "#202020",
  cursor: "#ae4e20",
  cursorAccent: "#ffffff",
  selectionBackground: "#ae4e2033",
  black: "#202020",
  red: "#b5283a",
  green: "#15704f",
  yellow: "#86600d",
  blue: "#2457a6",
  magenta: "#8a3fa0",
  cyan: "#0e6d7a",
  white: "#e4e4e4",
  brightBlack: "#686868",
  brightRed: "#cf3347",
  brightGreen: "#1c8a62",
  brightYellow: "#a67714",
  brightBlue: "#316cc7",
  brightMagenta: "#a34ebd",
  brightCyan: "#148796",
  brightWhite: "#ffffff",
};

const DARK_THEME: ITheme = {
  background: "#121215",
  foreground: "#f0f0f0",
  cursor: "#f29b6d",
  cursorAccent: "#121215",
  selectionBackground: "#f29b6d38",
  black: "#1c1c21",
  red: "#ff97a1",
  green: "#6ad3a5",
  yellow: "#e5bf74",
  blue: "#7cb3ff",
  magenta: "#d29bff",
  cyan: "#6ed3e0",
  white: "#e4e4e4",
  brightBlack: "#7a7a7a",
  brightRed: "#ffb3ba",
  brightGreen: "#8be0ba",
  brightYellow: "#f0d08f",
  brightBlue: "#9ec7ff",
  brightMagenta: "#e1b8ff",
  brightCyan: "#93e1eb",
  brightWhite: "#ffffff",
};

function getTerminalTheme(theme: Theme): ITheme {
  return theme === "light" ? LIGHT_THEME : DARK_THEME;
}

const STATUS_LABEL: Record<ConnectionStatus, string> = {
  connecting: "Connecting…",
  connected: "Connected",
  exited: "Exited",
};

function TerminalInstance({
  sessionId,
  terminalId,
  reconnectKey,
  active,
  expanded,
  theme,
  onStatusChange,
}: TerminalInstanceProps) {
  const viewport = useRef<HTMLDivElement>(null);
  const terminalRef = useRef<Terminal | null>(null);
  const sendResizeRef = useRef<(() => void) | null>(null);
  const initialThemeRef = useRef<Theme>(theme);
  initialThemeRef.current = theme;
  const activeRef = useRef<boolean>(active);
  activeRef.current = active;
  const onStatusChangeRef = useRef(onStatusChange);
  onStatusChangeRef.current = onStatusChange;

  useEffect(() => {
    if (terminalRef.current) {
      terminalRef.current.options.theme = getTerminalTheme(theme);
    }
  }, [theme]);

  useEffect(() => {
    if (!active) return;
    const frame = requestAnimationFrame(() => {
      sendResizeRef.current?.();
      terminalRef.current?.focus();
    });
    return () => cancelAnimationFrame(frame);
  }, [active, expanded]);

  useEffect(() => {
    const container = viewport.current;
    if (!container) return;

    onStatusChangeRef.current("connecting");

    const term = new Terminal({
      cursorBlink: true,
      fontFamily: '"SF Mono", "SFMono-Regular", Menlo, Consolas, "Liberation Mono", monospace',
      fontSize: 13,
      lineHeight: 1.35,
      scrollback: 5000,
      theme: getTerminalTheme(initialThemeRef.current),
    });
    const fitAddon = new FitAddon();
    const webLinksAddon = new WebLinksAddon();
    term.loadAddon(fitAddon);
    term.loadAddon(webLinksAddon);
    term.open(container);
    terminalRef.current = term;

    let disposed = false;
    let frameId = 0;

    const ws = new WebSocket(terminalWebSocketUrl(sessionId, terminalId));

    const sendResize = () => {
      if (disposed || container.clientWidth === 0 || container.clientHeight === 0) return;
      try {
        fitAddon.fit();
      } catch {
        return;
      }
      if (ws.readyState === WebSocket.OPEN) {
        ws.send(JSON.stringify({ type: "resize", cols: term.cols, rows: term.rows }));
      }
    };
    sendResizeRef.current = sendResize;

    const scheduleFit = () => {
      if (frameId) cancelAnimationFrame(frameId);
      frameId = requestAnimationFrame(() => {
        frameId = 0;
        sendResize();
      });
    };

    const observer = new ResizeObserver(scheduleFit);
    observer.observe(container);

    const dataDisposable = term.onData((data) => {
      if (ws.readyState === WebSocket.OPEN) {
        ws.send(JSON.stringify({ type: "input", data }));
      }
    });

    ws.onopen = () => {
      if (disposed) return;
      onStatusChangeRef.current("connected");
      sendResize();
      if (activeRef.current) {
        term.focus();
      }
    };

    ws.onmessage = (event) => {
      if (disposed || typeof event.data !== "string") return;
      try {
        const msg = JSON.parse(event.data) as { type?: string; data?: string; message?: string };
        if (msg.type === "output" && typeof msg.data === "string") {
          term.write(msg.data);
        } else if (msg.type === "exit") {
          onStatusChangeRef.current("exited");
        } else if (msg.type === "error" && typeof msg.message === "string") {
          term.write(`\r\n\x1b[31m${msg.message}\x1b[0m\r\n`);
        }
      } catch {
        // Ignore malformed frames.
      }
    };

    ws.onclose = () => {
      if (!disposed) onStatusChangeRef.current("exited");
    };

    ws.onerror = () => {
      if (!disposed) onStatusChangeRef.current("exited");
    };

    scheduleFit();

    return () => {
      disposed = true;
      if (frameId) cancelAnimationFrame(frameId);
      observer.disconnect();
      dataDisposable.dispose();
      sendResizeRef.current = null;
      if (ws.readyState === WebSocket.OPEN || ws.readyState === WebSocket.CONNECTING) {
        ws.close();
      }
      terminalRef.current = null;
      term.dispose();
    };
  }, [sessionId, terminalId, reconnectKey]);

  return (
    <div className="workspace-terminal-instance" hidden={!active}>
      <div ref={viewport} className="workspace-terminal-viewport" />
    </div>
  );
}

export function WorkspaceTerminal({ sessionId, onClose, onBack }: Props) {
  const { theme } = useTheme();
  const [expanded, setExpanded] = useState(false);
  const nextNumberRef = useRef(2);
  const [tabs, setTabs] = useState<TerminalTab[]>(() => [
    { id: "terminal-1", title: "Terminal 1", status: "connecting", reconnectKey: 0 },
  ]);
  const [activeId, setActiveId] = useState("terminal-1");

  const dialog = useRef<HTMLDialogElement>(null);

  const activeTab = tabs.find((tab) => tab.id === activeId) ?? tabs[0];

  useLayoutEffect(() => {
    const panel = dialog.current;
    if (!panel) return;
    panel.close();
    if (expanded) panel.showModal();
    else panel.show();
  }, [expanded]);

  const addTab = () => {
    const n = nextNumberRef.current++;
    const id = `terminal-${n}`;
    setTabs((prev) => [...prev, { id, title: `Terminal ${n}`, status: "connecting", reconnectKey: 0 }]);
    setActiveId(id);
  };

  const closeTab = (tabId: string) => {
    const nextTabs = tabs.filter((tab) => tab.id !== tabId);
    if (nextTabs.length === 0) {
      dialog.current?.close();
      onClose();
      return;
    }
    setTabs(nextTabs);
    if (activeId === tabId) {
      const idx = tabs.findIndex((tab) => tab.id === tabId);
      setActiveId(nextTabs[Math.min(idx, nextTabs.length - 1)].id);
    }
  };

  const updateTabStatus = useCallback((tabId: string, status: ConnectionStatus) => {
    setTabs((prev) => prev.map((tab) => (tab.id === tabId ? { ...tab, status } : tab)));
  }, []);

  return (
    <dialog
      ref={dialog}
      id="workspace-terminal-panel"
      className={`workspace-files workspace-terminal${expanded ? " workspace-files-expanded" : ""}`}
      aria-labelledby="workspace-terminal-title"
      onCancel={(event) => {
        event.preventDefault();
        if (expanded) setExpanded(false);
      }}
      onKeyDown={(event) => {
        if (expanded) event.stopPropagation();
      }}
    >
      <div className="workspace-files-heading">
        {onBack && (
          <button
            type="button"
            className="icon-button"
            onClick={() => {
              dialog.current?.close();
              onBack();
            }}
            aria-label="Back to side pane"
            title="Back to side pane"
          >
            <ArrowLeft size={16} />
          </button>
        )}
        <h2 id="workspace-terminal-title">Terminal</h2>
        <span className="workspace-terminal-status" data-status={activeTab.status} role="status">
          {STATUS_LABEL[activeTab.status]}
        </span>
        <button
          type="button"
          className="icon-button"
          onClick={addTab}
          aria-label="New terminal"
          title="New terminal"
        >
          <Plus size={15} />
        </button>
        <button
          type="button"
          className="icon-button"
          onClick={() =>
            setTabs((prev) =>
              prev.map((tab) => (tab.id === activeTab.id ? { ...tab, reconnectKey: tab.reconnectKey + 1 } : tab)),
            )
          }
          aria-label="Restart terminal"
          title="Restart terminal"
        >
          <RotateCw size={15} />
        </button>
        <button
          type="button"
          className="icon-button"
          onClick={() => setExpanded((value) => !value)}
          aria-label={expanded ? "Restore side panel" : "Expand terminal"}
          title={expanded ? "Restore side panel (Esc)" : "Expand terminal"}
        >
          {expanded ? <Minimize2 size={16} /> : <Maximize2 size={16} />}
        </button>
        <button
          type="button"
          className="icon-button"
          onClick={() => {
            dialog.current?.close();
            onClose();
          }}
          aria-label="Close terminal"
          title="Close terminal"
        >
          <X size={16} />
        </button>
      </div>
      <nav className="workspace-terminal-tabs" aria-label="Terminal tabs">
        {tabs.map((tab) => {
          const isActive = tab.id === activeTab.id;
          return (
            <div key={tab.id} className="workspace-terminal-tab" data-active={isActive}>
              <button
                type="button"
                aria-pressed={isActive}
                onClick={() => setActiveId(tab.id)}
              >
                <span className="workspace-terminal-tab-dot" data-status={tab.status} aria-hidden="true" />
                <span>{tab.title}</span>
              </button>
              <button
                type="button"
                className="icon-button"
                aria-label={`Close ${tab.title}`}
                title={`Close ${tab.title}`}
                onClick={() => closeTab(tab.id)}
              >
                <X size={13} />
              </button>
            </div>
          );
        })}
      </nav>
      <div className="workspace-terminal-body">
        {tabs.map((tab) => (
          <TerminalInstance
            key={tab.id}
            sessionId={sessionId}
            terminalId={tab.id}
            reconnectKey={tab.reconnectKey}
            active={tab.id === activeTab.id}
            expanded={expanded}
            theme={theme}
            onStatusChange={(status) => updateTabStatus(tab.id, status)}
          />
        ))}
      </div>
    </dialog>
  );
}
