import { useEffect, useRef, useState } from "react";
import { ArrowLeft, FolderOpen, Keyboard, Palette, ShieldCheck, Boxes } from "lucide-react";
import { ProviderSettings } from "./ProviderSettings";
import { WorkspaceSettingsPanel } from "./WorkspaceSettingsPanel";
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

export function SettingsScreen({ workspacePath, workspaceId, onRegister, onChooseWorkspace, onClose }: {
  workspacePath?: string;
  workspaceId?: string;
  onRegister: (path: string, id: string) => void;
  onChooseWorkspace: () => void;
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
                  : "Configure run limits and tool permissions for your workspace."}</p>
            </header>
            {page === "General" && <>
              <section className="preferences-section" aria-labelledby="shortcuts-heading">
                <h3 id="shortcuts-heading"><Keyboard size={17} />Keyboard shortcuts</h3>
                <div className="preference-group">
                  {shortcuts.map(([name, keys]) =>
                    <div key={name} className="preference-row"><strong>{name}</strong><kbd>{keys}</kbd></div>)}
                </div>
              </section>
            </>}
            {page === "Providers" && <ProviderSettings />}
            {page === "Agent & access" && (workspacePath ? (
              <WorkspaceSettingsPanel key={workspacePath} workspacePath={workspacePath}
                workspaceId={workspaceId} onRegister={onRegister} />
            ) : (
              <section className="preferences-section">
                <h3>No workspace selected</h3>
                <p>Open a workspace to configure its run limits, disabled tools, and tool approvals.</p>
                <button type="button" className="secondary-button" onClick={onChooseWorkspace}>
                  <FolderOpen size={16} />Choose workspace
                </button>
              </section>
            ))}
          </div>
        </main>
      </div>
    </dialog>
  );
}
