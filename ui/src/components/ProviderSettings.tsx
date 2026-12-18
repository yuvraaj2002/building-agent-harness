import { useEffect, useId, useRef, useState, type FormEvent } from "react";
import { AlertCircle, Check, Eye, EyeOff, KeyRound, ChevronDown, Zap } from "lucide-react";
import { getProviderKeyStatuses, saveProviderKey, type KeyProvider, type ProviderKeyStatus } from "../api/client";

const providers = [
  { id: "openrouter", name: "OpenRouter", detail: "Access free and paid models with one key." },
  { id: "deepseek", name: "DeepSeek", detail: "Use your DeepSeek account directly." },
  { id: "groq", name: "Groq", detail: "Run models hosted on GroqCloud." },
  { id: "ollama", name: "Ollama", detail: "Run local models through your Ollama server." },
] as const;

type ValidationOutcome = "verified" | "endpoint_checked" | "skipped";

function ProviderKeyForm({ id, name, initialUrl, onSaved, onCancel }: {
  id: KeyProvider;
  name: string;
  initialUrl: string | null;
  onSaved: (baseUrl: string | null, outcome: ValidationOutcome) => void;
  onCancel?: () => void;
}) {
  const keyId = useId();
  const endpointId = useId();
  const [visible, setVisible] = useState(false);
  const [key, setKey] = useState("");
  const [baseUrl, setBaseUrl] = useState(initialUrl ?? "");
  const [validate, setValidate] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const customUrl = baseUrl.trim();
  const shouldValidate = !customUrl || validate;

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const apiKey = key.trim();
    if ((id !== "ollama" && !apiKey) || saving) return;
    setSaving(true);
    setVisible(false);
    setError("");
    try {
      await saveProviderKey({
        provider: id,
        ...(apiKey ? { apiKey } : {}),
        ...(customUrl ? { baseUrl: customUrl, validate } : {}),
      });
      setKey("");
      onSaved(customUrl || null, !shouldValidate ? "skipped" : customUrl ? "endpoint_checked" : "verified");
    } catch (error) {
      setError(error instanceof Error ? error.message : "Try again in a moment.");
    } finally {
      setSaving(false);
    }
  }

  return (
    <form className="provider-form" onSubmit={submit}>
      <div className="settings-field">
        <label htmlFor={keyId}>{name} API key{ id === "ollama" && " (optional for local servers)"}</label>
        <div className="provider-key">
          <KeyRound size={15} aria-hidden="true" />
          <input id={keyId} type={visible ? "text" : "password"} autoComplete="off"
            spellCheck={false} autoCapitalize="none" placeholder={id === "ollama" ? "Optional for local Ollama" : "Enter API key"}
            required={id !== "ollama"} maxLength={4096} disabled={saving} value={key}
            onChange={event => { setKey(event.target.value); setError(""); }}
            autoFocus={Boolean(onCancel)} />
          <button type="button" className="icon-button" aria-label={visible ? "Hide key" : "Show key"}
            disabled={saving} onClick={() => setVisible(!visible)}>
            {visible ? <EyeOff size={16} /> : <Eye size={16} />}
          </button>
        </div>
      </div>
      <details className="provider-endpoint" open={initialUrl ? true : undefined}>
        <summary>Custom endpoint</summary>
        <div className="settings-field">
          <label htmlFor={endpointId}>Base URL</label>
          <input id={endpointId} type="url" spellCheck={false} autoComplete="off"
            placeholder={id === "ollama" ? "http://localhost:11434/v1" : "https://example.com/v1"}
            maxLength={2048} value={baseUrl} disabled={saving}
            onChange={event => { setBaseUrl(event.target.value); setError(""); }} />
          <small>Leave blank to use the provider’s default endpoint.</small>
          {customUrl && <label className="provider-validation">
            <input type="checkbox" checked={validate} disabled={saving}
              onChange={event => { setValidate(event.target.checked); setError(""); }} />
            Validate before saving
          </label>}
        </div>
      </details>
      {error && <div className="provider-notice" data-tone="error" role="alert">
        <span className="provider-notice-icon"><AlertCircle size={17} aria-hidden="true" /></span>
        <div><strong>Couldn’t save your API key</strong><p>{error}</p></div>
      </div>}
      <div className="provider-form-actions">
        {onCancel && <button type="button" className="secondary-button" disabled={saving} onClick={onCancel}>Cancel</button>}
        <button type="submit" className="primary-button" disabled={(id !== "ollama" && !key.trim()) || saving}>
          {saving ? (shouldValidate ? "Checking and saving…" : "Saving…") : id === "ollama" ? "Save Ollama settings" : "Save API key"}
        </button>
      </div>
    </form>
  );
}

function ProviderKeyPanel({ provider, credential, onSaved, onRefresh }: {
  provider: typeof providers[number];
  credential: ProviderKeyStatus;
  onSaved: (credential: ProviderKeyStatus) => void;
  onRefresh: () => void;
}) {
  const [editing, setEditing] = useState(false);
  const [outcome, setOutcome] = useState<ValidationOutcome>();
  const receipt = useRef<HTMLDivElement>(null);
  const { name, id } = provider;
  const unavailable = credential.status === "unavailable";
  const fromEnvironment = credential.source === "environment";
  const missing = credential.status === "not_configured";

  useEffect(() => {
    if (outcome && !editing) receipt.current?.focus();
  }, [outcome, editing]);

  if (editing || missing) {
    return <ProviderKeyForm id={id} name={name} initialUrl={credential.baseUrl}
      onCancel={missing ? undefined : () => setEditing(false)}
      onSaved={(baseUrl, result) => {
        setOutcome(result);
        onSaved({ provider: id, status: "configured", source: "keyring", baseUrl });
        setEditing(false);
      }} />;
  }

  let detail = id === "ollama"
    ? "Your Ollama endpoint is saved on this device and available for future requests."
    : "Stored securely on this device and available for future requests.";
  if (unavailable) detail = "Harness couldn’t read this key. Check your OS keyring or replace the key.";
  else if (fromEnvironment) detail = "Harness is using a key from the backend process environment.";
  else if (outcome === "verified") detail = `Verified and ready for future ${name} requests.`;
  else if (outcome === "endpoint_checked") detail = "The endpoint passed the connection check.";
  else if (outcome === "skipped") detail = "Saved for your custom endpoint. Validation was skipped.";

  return (
    <div className="provider-form">
      <div className="provider-notice" data-tone={unavailable ? "warning" : "success"}>
        <span className="provider-notice-icon">
          {unavailable ? <AlertCircle size={17} aria-hidden="true" /> : <Check size={17} aria-hidden="true" />}
        </span>
        <div className="provider-notice-copy" role="status" tabIndex={-1} ref={receipt}>
          <strong>{unavailable ? `${name} key unavailable` : fromEnvironment ? `${name} API key configured` : id === "ollama" ? `${name} settings saved` : `${name} API key saved`}</strong>
          <p>{detail}</p>
          {credential.baseUrl && <small>{credential.baseUrl}</small>}
        </div>
        <div className="provider-form-actions">
          {unavailable && <button type="button" className="secondary-button" onClick={onRefresh}>Check again</button>}
          <button type="button" className="secondary-button" onClick={() => setEditing(true)}>
            {fromEnvironment ? "Save a key in Harness" : id === "ollama" ? "Edit settings" : "Replace key"}
          </button>
        </div>
      </div>
    </div>
  );
}

export function ProviderSettings() {
  const [expanded, setExpanded] = useState<KeyProvider | null>(null);
  const [statuses, setStatuses] = useState<ProviderKeyStatus[] | "error" | null>(null);
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    const controller = new AbortController();
    getProviderKeyStatuses(controller.signal).then(
      result => { if (!controller.signal.aborted) setStatuses(result); },
      () => { if (!controller.signal.aborted) setStatuses("error"); },
    );
    return () => controller.abort();
  }, [attempt]);

  function refresh() {
    setStatuses(null);
    setAttempt(current => current + 1);
  }

  return (
    <>
      <section className="preferences-section">
      <h3>Model providers</h3>
      <p>Cloud keys are stored in your operating system’s keyring. Ollama can use a local server without a key.</p>
      {statuses === null && <p role="status">Checking provider keys…</p>}
      {statuses === "error" && <div className="provider-notice provider-status-error" data-tone="error">
        <span className="provider-notice-icon"><AlertCircle size={17} aria-hidden="true" /></span>
        <div role="alert"><strong>Couldn’t check your provider keys</strong><p>Check that Harness is running and try again.</p></div>
        <div className="provider-form-actions"><button type="button" className="secondary-button" onClick={refresh}>Try again</button></div>
      </div>}
      <div className="preference-group">
        {providers.map(provider => {
          const { id, name, detail } = provider;
          const credential = Array.isArray(statuses) ? statuses.find(status => status.provider === id) : undefined;
          const open = expanded === id && credential !== undefined;
          const badge = credential?.status === "configured" ? (credential.source === "environment" ? "Environment key" : "Key saved")
            : credential?.status === "unavailable" ? "Key unavailable" : credential ? "No key" : null;
          return (
            <div className="cloud-entry" key={id}>
              <button type="button" className="preference-row" aria-expanded={open}
                disabled={!credential}
                onClick={() => setExpanded(open ? null : id)}>
                <span className="provider-symbol" data-provider={name}>
                  {id === "groq" ? <Zap size={22} aria-hidden="true" /> : <img src={`/providers/${id}.png`} alt="" />}
                </span>
                <span>
                  <span className="provider-title">
                    <strong>{name}</strong>
                    {badge && <span className="provider-status-badge" data-status={credential?.status}>{badge}</span>}
                  </span>
                  <small>{detail}</small>
                </span>
                <ChevronDown className="provider-chevron" size={17} aria-hidden="true" />
              </button>
              {open && <ProviderKeyPanel provider={provider} credential={credential}
                onRefresh={refresh}
                onSaved={saved => setStatuses(current =>
                  Array.isArray(current) ? current.map(status => status.provider === id ? saved : status) : current
                )} />}
            </div>
          );
        })}
      </div>
      </section>
    </>
  );
}
