import { useEffect, useId, useRef, useState } from "react";
import { ArrowLeft, ChevronDown, Boxes, Palette, ShieldCheck, SlidersHorizontal, Keyboard, Check, Moon, Sun } from "lucide-react";
import { ProviderSettings } from "./ProviderSettings";
import "../styles/settings.css";

const sections = [
  { name: "Providers", icon: Boxes },
  { name: "Appearance", icon: Palette },
  { name: "Agent behavior", icon: SlidersHorizontal },
  { name: "Permissions", icon: ShieldCheck },
  { name: "Shortcuts", icon: Keyboard },
] as const;

const previews = {
  "Agent behavior": [
    ["Response style", "How much detail the agent should include.", "Balanced", "Concise", "Detailed"],
    ["Planning", "When to outline the approach before editing.", "Complex tasks", "Always", "Never"],
    ["Run checks", "When to run project checks after edits.", "After changes", "On request"],
  ],
  Permissions: [
    ["Read project files", "Inspect files in the active workspace.", "Allow", "Ask", "Deny"],
    ["Edit files", "Create and modify project files.", "Ask", "Allow", "Deny"],
    ["Run commands", "Execute a command in the workspace.", "Ask", "Deny"],
  ],
};

function PreferencePicker({ name, options, value, onChange }: {
  name: string;
  options: string[];
  value: string;
  onChange: (value: string) => void;
}) {
  const id = useId();
  const trigger = useRef<HTMLButtonElement>(null);
  const menu = useRef<HTMLDivElement>(null);

  function positionMenu() {
    const panel = menu.current;
    const anchor = trigger.current?.getBoundingClientRect();
    if (!panel || !anchor) return;
    panel.style.right = Math.max(12, window.innerWidth - anchor.right) + "px";
    panel.style.minWidth = anchor.width + "px";
    const below = anchor.bottom + 6;
    panel.style.top = (below + panel.offsetHeight < window.innerHeight - 8
      ? below : Math.max(8, anchor.top - panel.offsetHeight - 6)) + "px";
  }

  return (
    <div className="preference-picker">
      <button ref={trigger} popoverTarget={id} aria-label={name + ", " + value} aria-haspopup="menu"
        onKeyDown={event => {
          if (event.key === "ArrowDown" || event.key === "ArrowUp") {
            event.preventDefault();
            menu.current?.showPopover();
          }
        }}>
        {value}<ChevronDown size={15} />
      </button>
      <div id={id} ref={menu} popover="auto" role="menu" aria-label={name}
        onToggle={event => {
          if (event.newState !== "open") return;
          positionMenu();
          menu.current?.querySelector<HTMLButtonElement>('[aria-checked="true"]')?.focus();
        }}
        onKeyDown={event => {
          const items = Array.from(event.currentTarget.querySelectorAll("button"));
          const index = items.indexOf(document.activeElement as HTMLButtonElement);
          const targets: Record<string, number> = {
            ArrowDown: (index + 1) % items.length,
            ArrowUp: (index + items.length - 1) % items.length,
            Home: 0,
            End: items.length - 1,
          };
          if (event.key === "Tab") menu.current?.hidePopover();
          if (event.key in targets) {
            event.preventDefault();
            items[targets[event.key]].focus();
          }
        }}>
        {options.map(option => (
          <button key={option} role="menuitemradio" aria-checked={option === value} tabIndex={-1}
            onClick={() => {
              onChange(option);
              menu.current?.hidePopover();
              trigger.current?.focus();
            }}>
            {option}{option === value && <Check size={15} />}
          </button>
        ))}
      </div>
    </div>
  );
}

export function SettingsScreen({ theme, setTheme, onClose }: {
  theme: string;
  setTheme: (theme: string) => void;
  onClose: () => void;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [page, setPage] = useState<typeof sections[number]["name"]>("Providers");
  const [choices, setChoices] = useState<Record<string, string>>({});
  useEffect(() => {
    const element = dialog.current;
    element?.showModal();
    return () => element?.close();
  }, []);
  return (
    <dialog className="settings-screen" ref={dialog} aria-label="Settings" onCancel={onClose}>
      <div className="preferences-layout">
        <nav aria-label="Settings sections">
          <button className="preferences-back" onClick={onClose}><ArrowLeft size={16} />Back to chat</button>
          <h1>Settings</h1>
          <div className="preferences-links">
            {sections.map(({ name, icon: Icon }) => (
              <button key={name} aria-current={page === name ? "page" : undefined} onClick={() => setPage(name)}>
                <Icon size={17} />{name}
              </button>
            ))}
          </div>
        </nav>
        <div className="preferences-scroll" key={page} onScroll={event => {
          event.currentTarget.querySelector<HTMLElement>(".preference-picker :popover-open")?.hidePopover();
        }}>
          <div className="preferences-pane">
            <h2>{page}</h2>
            {page === "Providers" && <ProviderSettings />}
            {page === "Appearance" && <>
              <p>Choose how Harness looks on this device.</p>
              <div className="theme-samples">
                {(["light", "dark"] as const).map(mode => (
                  <button key={mode} data-mode={mode} aria-pressed={theme === mode} onClick={() => setTheme(mode)}>
                    <div className="theme-sample" aria-hidden="true"><i /><i /><i /></div>
                    <span>{mode === "light" ? <Sun size={16} /> : <Moon size={16} />}
                      {mode === "light" ? "Day" : "Night"}{theme === mode && <Check size={16} />}
                    </span>
                  </button>
                ))}
              </div>
            </>}
            {(page === "Agent behavior" || page === "Permissions") && <>
              <p>Preview only. These sample choices reset when you close Settings and have no effect on runs.</p>
              {previews[page].map(([name, detail, ...options]) => (
                <div className="preference-row" key={name}>
                  <span><strong>{name}</strong><small>{detail}</small></span>
                  <PreferencePicker name={name} options={options} value={choices[name] ?? options[0]}
                    onChange={value => setChoices({ ...choices, [name]: value })} />
                </div>
              ))}
            </>}
            {page === "Shortcuts" && <>
              <p>Use these keyboard shortcuts in Harness.</p>
              {[
                ["Search chats", "⌘ / Ctrl + K"],
                ["New chat", "⌘ / Ctrl + Shift + O"],
                ["Zoom in", "⌘ / Ctrl + Plus"],
                ["Zoom out", "⌘ / Ctrl + Minus"],
                ["Reset zoom", "⌘ / Ctrl + 0"],
                ["Close settings", "Esc"],
              ].map(([name, keys]) =>
                <div key={name} className="preference-row"><strong>{name}</strong><kbd>{keys}</kbd></div>)}
            </>}
          </div>
        </div>
      </div>
    </dialog>
  );
}
