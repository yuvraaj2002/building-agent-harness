import { useState } from "react";
import { Eye, EyeOff, KeyRound, Plus, Minus } from "lucide-react";

const cloudProviders = [
  { name: "OpenRouter", detail: "Access free and paid models with one key." },
  { name: "DeepSeek", detail: "Use your DeepSeek account directly." },
  { name: "OpenAI", detail: "Use GPT models with an OpenAI project key." },
  { name: "Google", detail: "Access Gemini with a Google AI Studio key." },
];

function KeyPreview({ name }: { name: string }) {
  const [visible, setVisible] = useState(false);
  const [key, setKey] = useState("");
  return (
    <div className="settings-field key-preview">
      <label htmlFor="provider-key">{name} API key</label>
      <div className="provider-key">
        <KeyRound size={15} />
        <input id="provider-key" type={visible ? "text" : "password"} autoComplete="off"
          spellCheck={false} autoCapitalize="none" placeholder="Enter a sample key"
          value={key} onChange={event => setKey(event.target.value)} aria-describedby="key-note" />
        <button className="icon-button" aria-label={visible ? "Hide key" : "Show key"} onClick={() => setVisible(!visible)}>
          {visible ? <EyeOff size={16} /> : <Eye size={16} />}
        </button>
      </div>
      <small id="key-note">Preview only. The key stays here until you close this panel. Chats still use Ollama.</small>
    </div>
  );
}

export function ProviderPreview() {
  const [expanded, setExpanded] = useState("OpenRouter");
  return (
    <>
      <p>Manage local models and explore cloud connections.</p>
      <h3>Local provider</h3>
      <div className="preference-group">
        <div className="preference-row">
          <span className="provider-symbol"><img src="/providers/ollama.png" alt="" /></span>
          <span><strong>Ollama</strong><small>LiquidAI LFM 2.5 · Runs on this device</small></span>
          <span className="provider-default">Default</span>
        </div>
      </div>
      <h3>Cloud providers <small>Preview</small></h3>
      <div className="preference-group">
        {cloudProviders.map(({ name, detail }) => {
          const open = expanded === name;
          return (
            <div className="cloud-entry" key={name}>
              <button className="preference-row" aria-expanded={open} onClick={() => setExpanded(open ? "" : name)}>
                <span className="provider-symbol" data-provider={name}><img src={`/providers/${name.toLowerCase()}.png`} alt="" /></span>
                <span><strong>{name}</strong><small>{detail}</small></span>
                <span className="provider-action">{open ? <Minus size={14} /> : <Plus size={14} />}{open ? "Close" : "Set up"}</span>
              </button>
              {open && <KeyPreview name={name} />}
            </div>
          );
        })}
      </div>
    </>
  );
}
