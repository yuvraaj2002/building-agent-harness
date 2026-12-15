import { useId, useState, type FormEvent } from "react";
import { Eye, EyeOff, KeyRound, Minus, Plus } from "lucide-react";
import { saveProviderKey, type KeyProvider } from "../api/client";

const providers = [
  { id: "openrouter", name: "OpenRouter", detail: "Access free and paid models with one key." },
  { id: "deepseek", name: "DeepSeek", detail: "Use your DeepSeek account directly." },
] as const;

function ProviderKeyForm({ id, name }: typeof providers[number]) {
  const keyId = useId();
  const endpointId = useId();
  const [visible, setVisible] = useState(false);
  const [key, setKey] = useState("");
  const [baseUrl, setBaseUrl] = useState("");
  const [validate, setValidate] = useState(true);
  const [saving, setSaving] = useState(false);
  const [feedback, setFeedback] = useState<{ error: boolean; text: string } | null>(null);
  const customUrl = baseUrl.trim();

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const apiKey = key.trim();
    if (!apiKey || saving) return;
    setSaving(true);
    setVisible(false);
    setFeedback(null);
    try {
      await saveProviderKey({
        provider: id,
        apiKey,
        ...(customUrl ? { baseUrl: customUrl, validate } : {}),
      });
      setKey("");
      setFeedback({ error: false, text: "API key saved to the OS keyring." });
    } catch (error) {
      setFeedback({ error: true, text: error instanceof Error ? error.message : "Could not save the API key." });
    } finally {
      setSaving(false);
    }
  }

  return (
    <form className="provider-form" onSubmit={submit}>
      <div className="settings-field">
        <label htmlFor={keyId}>{name} API key</label>
        <div className="provider-key">
          <KeyRound size={15} aria-hidden="true" />
          <input id={keyId} type={visible ? "text" : "password"} autoComplete="off"
            spellCheck={false} autoCapitalize="none" placeholder="Enter API key"
            required maxLength={4096} disabled={saving} value={key}
            onChange={event => { setKey(event.target.value); setFeedback(null); }} />
          <button type="button" className="icon-button" aria-label={visible ? "Hide key" : "Show key"}
            disabled={saving} onClick={() => setVisible(!visible)}>
            {visible ? <EyeOff size={16} /> : <Eye size={16} />}
          </button>
        </div>
      </div>
      <details className="provider-endpoint">
        <summary>Custom endpoint</summary>
        <div className="settings-field">
          <label htmlFor={endpointId}>Base URL</label>
          <input id={endpointId} type="url" spellCheck={false} autoComplete="off"
            placeholder="https://example.com/v1" maxLength={2048} value={baseUrl} disabled={saving}
            onChange={event => { setBaseUrl(event.target.value); setFeedback(null); }} />
          <small>Leave blank to use the provider’s default endpoint.</small>
          {customUrl && <label className="provider-validation">
            <input type="checkbox" checked={validate} disabled={saving}
              onChange={event => { setValidate(event.target.checked); setFeedback(null); }} />
            Validate before saving
          </label>}
        </div>
      </details>
      {feedback && <p className={feedback.error ? "field-error" : "provider-saved"}
        role={feedback.error ? "alert" : "status"}>{feedback.text}</p>}
      <button type="submit" className="primary-button" disabled={!key.trim() || saving}>
        {saving ? "Saving…" : "Save API key"}
      </button>
    </form>
  );
}

export function ProviderSettings() {
  const [expanded, setExpanded] = useState<KeyProvider | null>("openrouter");
  return (
    <>
      <p>Save or replace keys for your cloud providers.</p>
      <div className="preference-group">
        {providers.map(provider => {
          const { id, name, detail } = provider;
          const open = expanded === id;
          return (
            <div className="cloud-entry" key={id}>
              <button type="button" className="preference-row" aria-expanded={open}
                onClick={() => setExpanded(open ? null : id)}>
                <span className="provider-symbol" data-provider={name}><img src={`/providers/${id}.png`} alt="" /></span>
                <span><strong>{name}</strong><small>{detail}</small></span>
                <span className="provider-action">{open ? <Minus size={14} /> : <Plus size={14} />}{open ? "Close" : "Set up"}</span>
              </button>
              {open && <ProviderKeyForm {...provider} />}
            </div>
          );
        })}
      </div>
    </>
  );
}
