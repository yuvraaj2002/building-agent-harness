import { ArrowRight, Cpu, FolderOpen, GitBranch, Layers, Radio } from "lucide-react";
import { Mark } from "./Conversation";

export function WelcomeScreen({ model, booting, error, onStart }: {
  model: string;
  booting: boolean;
  error: string | null;
  onStart: () => void;
}) {
  return (
    <section className="onboarding" aria-labelledby="welcome-title">
      <div className="onboarding-intro">
        <div className="onboarding-brand"><Mark /><span>YOUR CODE. A CLEAR START.</span></div>
        <h1 id="welcome-title">Get to know<br />your codebase.</h1>
        <p>Bring a repository. Choose a starting point.<br />Explore the details with an agent on your machine.</p>
        <button className="primary-button onboarding-start" onClick={onStart} disabled={booting}>
          <FolderOpen size={18} /> {booting ? "Connecting…" : "Set up a workspace"} <ArrowRight size={17} />
        </button>
        <span className="onboarding-caption">Review your repository before anything starts.</span>
        <div className="onboarding-connection" role="status">
          <Radio size={16} />
          <span>{booting ? "Connecting to Harness" : error ? "Server connection needs attention" : "Harness server connected"}</span>
        </div>
        {error && <p className="onboarding-help">Start the local Harness API server, then reload the app. Repository setup needs a connection.</p>}
      </div>
      <div className="onboarding-panel">
        <div className="onboarding-panel-heading"><span>FROM REPOSITORY TO FIRST QUESTION</span><Layers size={18} /></div>
        <ol className="onboarding-steps">
          <li><span className="onboarding-step">01</span><div><h2>Choose your repository</h2><p>Pick a local Git project. We check its latest commit and any uncommitted changes.</p></div></li>
          <li><span className="onboarding-step">02</span><div><h2>Confirm your starting point</h2><p>Start a separate working copy from a commit. If you have local changes, you decide whether to leave them out.</p></div></li>
          <li><span className="onboarding-step">03</span><div><h2>Ask your first question</h2><p>Explore files, trace a feature, or understand a tricky piece of code. Follow the tool calls as the agent works.</p></div></li>
        </ol>
        <div className="onboarding-model"><Cpu size={17} /><div><span>Selected model · Ollama</span><strong>{model}</strong></div></div>
        <p className="onboarding-model-note">You can change the model during setup. It must be available in your local Ollama installation.</p>
      </div>
      <div className="onboarding-footnote"><GitBranch size={15} /><span>Your source files stay in place. A Git worktree provides a separate working copy, not a security sandbox.</span></div>
    </section>
  );
}
