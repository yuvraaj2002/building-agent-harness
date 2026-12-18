import { useEffect, useRef, useState } from "react";
import { Bot, Check, X, Zap } from "lucide-react";
import type { ModelCatalog } from "../config";

function ProviderLogo({ provider }: { provider: string }) {
  const [missing, setMissing] = useState(false);
  if (provider === "groq") return <span className="provider-logo-fallback" aria-hidden="true"><Zap size={18} /></span>;
  return missing ? <span className="provider-logo-fallback" aria-hidden="true"><Bot size={18} /></span> : (
    <img className={`model-provider-logo model-provider-logo-${provider}`} src={`/providers/${provider}.png`} alt="" onError={() => setMissing(true)} />
  );
}

export function ModelPicker({ model, provider, catalog, onClose, onSelect }: {
  model: string;
  provider: string;
  catalog: ModelCatalog;
  onClose: () => void;
  onSelect: (model: string) => Promise<boolean>;
}) {
  const picker = useRef<HTMLDivElement>(null);
  const [selected, setSelected] = useState(model);
  const [query, setQuery] = useState("");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    const handlePointerDown = (event: PointerEvent) => {
      if (!picker.current?.contains(event.target as Node)) onClose();
    };
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        event.preventDefault();
        onClose();
      }
    };
    document.addEventListener("pointerdown", handlePointerDown);
    document.addEventListener("keydown", handleKeyDown);
    picker.current?.querySelector<HTMLButtonElement>("button:not(:disabled)")?.focus();
    return () => {
      document.removeEventListener("pointerdown", handlePointerDown);
      document.removeEventListener("keydown", handleKeyDown);
    };
  }, [onClose]);

  const choose = async (nextModel: string) => {
    setSelected(nextModel);
    setSaving(true);
    setError("");
    try {
      if (await onSelect(nextModel)) onClose();
      else setError("Could not update the session model. Check the error shown in the app and try again.");
    } finally {
      setSaving(false);
    }
  };

  const applyManual = async () => {
    if (selected === model) return;
    await choose(selected);
  };

  return (
    <div ref={picker} className="model-picker" role="region" aria-label="Choose model">
      <div className="model-picker-heading">
        <div><strong>Models</strong><small>{provider} · {model}</small></div>
        <button type="button" className="icon-button" onClick={onClose} aria-label="Close model picker" disabled={saving}><X size={16} /></button>
      </div>
      <input className="model-picker-search" type="search" value={query} autoFocus
        placeholder="Access the top AI models" aria-label="Search models"
        onChange={event => setQuery(event.target.value)} disabled={saving} />
      {provider === "ollama" && <div className="model-picker-manual">
        <label htmlFor="ollama-model-id">Ollama model ID</label>
        <div>
          <input id="ollama-model-id" value={selected} maxLength={200} spellCheck={false}
            onChange={event => setSelected(event.target.value)} disabled={saving} />
          <button type="button" className="primary-button" onClick={() => void applyManual()} disabled={saving || selected === model}>Use</button>
        </div>
      </div>}
      <div className="model-dialog-options" role="group" aria-label="Provider models">
        {catalog.providers.map((providerCatalog) => {
          const sameProvider = providerCatalog.provider === provider;
          return <section className="model-provider-group" key={providerCatalog.provider}>
            <h3><ProviderLogo provider={providerCatalog.provider} />{providerCatalog.displayName}
              <small>{providerCatalog.status === "not_configured" ? "Configuration required" : providerCatalog.status === "offline" || providerCatalog.status === "unavailable" ? "Unavailable" : ""}</small>
            </h3>
            {providerCatalog.models.filter(option => `${option.displayName} ${option.modelId}`.toLowerCase().includes(query.trim().toLowerCase())).map((option) => {
              const selectable = sameProvider && (option.available || (provider === "ollama" && option.configured === false));
              const state = !sameProvider ? "New chat" : option.status === "not_configured" ? "Configuration required" : option.status === "offline" || option.status === "unavailable" ? "Unavailable" : "";
              return <button type="button" role="radio" aria-checked={selected === option.modelId}
                className="model-dialog-option" key={`${option.provider}:${option.modelId}`} disabled={saving || !selectable}
                onClick={() => void choose(option.modelId)}>
                <ProviderLogo provider={option.provider} />
                <span className="model-option-copy"><strong>{option.displayName}</strong><small>{option.modelId}</small></span>
                <span className="model-option-state">{selected === option.modelId ? <Check size={16} aria-hidden="true" /> : option.capabilities.includes("reasoning") ? "Max" : state}</span>
              </button>;
            })}
          </section>;
        })}
      </div>
      {error && <p className="field-error" role="alert">{error}</p>}
    </div>
  );
}
