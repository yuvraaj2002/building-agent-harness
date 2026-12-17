import { useEffect, useRef, useState } from "react";
import { ArrowLeft, Check, Keyboard, Laptop, Moon, Palette, ShieldCheck, Sun, Boxes } from "lucide-react";
import { ProviderSettings } from "./ProviderSettings";
import { AgentSettings } from "./AgentSettings";
import "../styles/settings.css";

const sections = [
  { name: "General", icon: Palette },
  { name: "Providers", icon: Boxes },
  { name: "Agent & access", icon: ShieldCheck },
] as const;

const shortcuts = [
  ["Search chats", "⌘ / Ctrl + K"],
  ["New chat", "⌘ / Ctrl + Shift + O"],
  ["Zoom in", "⌘ / Ctrl + Plus"],
  ["Zoom out", "⌘ / Ctrl + Minus"],
  ["Reset zoom", "⌘ / Ctrl + 0"],
  ["Close settings", "Esc"],
];

export function SettingsScreen({ theme, setTheme, access, accessTitle, onClose }: {
  theme: string;
  setTheme: (theme: string) => void;
  access: string;
  accessTitle: string;
  onClose: () => void;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [page, setPage] = useState<typeof sections[number]["name"]>("General");
  useEffect(() => {
    const element = dialog.current;
    element?.showModal();
    return () => element?.close();
  }, []);

  return (
    <dialog className="settings-screen" ref={dialog} aria-label="Settings"
      onCancel={event => { event.preventDefault(); onClose(); }}>
      <div className="preferences-layout">
        <nav aria-label="Settings sections">
          <button className="preferences-back" onClick={onClose}><ArrowLeft size={16} />Back to chat</button>
          <div className="preferences-brand">
            <img src="/mascot-icon.png" alt="" />
            <span><strong>Settings</strong><small>Harness preferences</small></span>
          </div>
          <div className="preferences-links">
            {sections.map(({ name, icon: Icon }) => (
              <button key={name} aria-current={page === name ? "page" : undefined} onClick={() => setPage(name)}>
                <Icon size={17} aria-hidden="true" />{name}
              </button>
            ))}
          </div>
        </nav>
        <main className="preferences-scroll" key={page}>
          <div className="preferences-pane">
            <header className="preferences-heading">
              <span className="preferences-eyebrow">Settings</span>
              <h2>{page}</h2>
              <p>{page === "General" ? "Personalize your Harness workspace."
                : page === "Providers" ? "Manage connections to your model providers."
                  : "Configure run limits and review workspace access."}</p>
            </header>
            {page === "General" && <>
              <section className="preferences-section" aria-labelledby="appearance-heading">
                <h3 id="appearance-heading">Appearance</h3>
                <p>Choose a theme for this device.</p>
                <div className="theme-samples">
                  {([["light", "Day", Sun], ["dark", "Night", Moon]] as const).map(([mode, label, Icon]) => (
                    <button key={mode} data-mode={mode} aria-pressed={theme === mode} onClick={() => setTheme(mode)}>
                      <div className="theme-sample" aria-hidden="true"><i /><i /><i /></div>
                      <span><Icon size={16} />{label}{theme === mode && <Check size={16} />}</span>
                    </button>
                  ))}
                </div>
              </section>
              <section className="preferences-section" aria-labelledby="shortcuts-heading">
                <h3 id="shortcuts-heading"><Keyboard size={17} />Keyboard shortcuts</h3>
                <div className="preference-group">
                  {shortcuts.map(([name, keys]) =>
                    <div key={name} className="preference-row"><strong>{name}</strong><kbd>{keys}</kbd></div>)}
                </div>
              </section>
            </>}
            {page === "Providers" && <ProviderSettings />}
            {page === "Agent & access" && <>
              <AgentSettings />
              <section className="preferences-section">
                <h3>Workspace access</h3>
                <div className="preference-group">
                  <div className="preference-row">
                    <span className="access-symbol"><ShieldCheck size={20} /></span>
                    <span className="access-copy"><strong>{access}</strong><small>{accessTitle}</small></span>
                  </div>
                </div>
              </section>
              <section className="preferences-section">
                <h3>How access works</h3>
                <div className="preference-group">
                  <div className="preference-row"><span className="access-copy"><strong>Workspace tools</strong>
                    <small>File and Git inspection are available when a workspace is attached.</small></span></div>
                  <div className="preference-row"><span className="access-copy"><strong>Editing</strong>
                    <small>Harness enables edits in managed session worktrees.</small></span></div>
                  <div className="preference-row"><span className="access-copy"><strong>Project checks</strong>
                    <small>Configured checks can run in managed worktrees when available.</small></span></div>
                </div>
                <p className="preferences-note"><Laptop size={15} />Access is determined by the current session.</p>
              </section>
            </>}
          </div>
        </main>
      </div>
    </dialog>
  );
}
