import { useEffect, useRef, useState } from "react";
import { ArrowLeft, Keyboard, Palette, Boxes, Sun, Moon, Check } from "lucide-react";
import { ProviderSettings } from "./ProviderSettings";
import "../styles/settings.css";
import { useTheme } from "../hooks/useTheme";

const sections = [
  { name: "General", icon: Palette },
  { name: "Providers", icon: Boxes },
] as const;

const shortcuts = [
  ["Search chats", "⌘ / Ctrl + K"],
  ["New chat", "⌘ / Ctrl + Shift + O"],
  ["Zoom in", "⌘ / Ctrl + Plus"],
  ["Zoom out", "⌘ / Ctrl + Minus"],
  ["Reset zoom", "⌘ / Ctrl + 0"],
  ["Close settings", "Esc"],
];

export function SettingsScreen({ onClose }: { onClose: () => void }) {
  const { theme, setTheme } = useTheme();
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
                : "Manage connections to your model providers."}</p>
            </header>
            {page === "General" && <>
              <section className="preferences-section" aria-labelledby="appearance-heading">
                <h3 id="appearance-heading"><Palette size={17} />Appearance</h3>
                <div className="theme-samples" role="group" aria-label="Color theme">
                  {(["light", "dark"] as const).map(mode => (
                    <button key={mode} type="button" data-mode={mode} aria-pressed={theme === mode}
                      onClick={() => setTheme(mode)}>
                      <div className="theme-sample" aria-hidden="true"><i /><i /><i /></div>
                      <span>{mode === "light" ? <Sun size={16} /> : <Moon size={16} />}
                        {mode === "light" ? "Light" : "Dark"}{theme === mode && <Check size={16} />}</span>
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

          </div>
        </main>
      </div>
    </dialog>
  );
}
