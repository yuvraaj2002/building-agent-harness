import { FolderOpen } from "lucide-react";
import { Landscape } from "./Landscape";

export function WelcomeScreen({ night, booting, onStart }: {
  night: boolean;
  booting: boolean;
  onStart: () => void;
}) {
  return (
    <section className="onboarding" aria-labelledby="welcome-title">
      <Landscape night={night} />
      <h1 id="welcome-title">Open a workspace</h1>
      <p>Choose a local Git repository. Harness creates a separate working copy for each chat.</p>
      <button className="primary-button" onClick={onStart} disabled={booting}>
        <FolderOpen size={17} /> {booting ? "Connecting…" : "Choose repository"}
      </button>
    </section>
  );
}
