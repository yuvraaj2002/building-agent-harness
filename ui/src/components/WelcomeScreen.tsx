import { FolderOpen } from "lucide-react";
import { Landscape } from "./Landscape";

export function WelcomeScreen({ booting, onStart }: {
  booting: boolean;
  onStart: () => void;
}) {
  return (
    <section className="onboarding" aria-labelledby="welcome-title">
      <Landscape />
      <h1 id="welcome-title">Open a workspace</h1>
      <p>Choose a local Git repository. Chats use the repository directly.</p>
      <button className="primary-button" onClick={onStart} disabled={booting}>
        <FolderOpen size={17} /> {booting ? "Connecting…" : "Choose repository"}
      </button>
    </section>
  );
}
