import { useEffect, useId, useRef, useState } from "react";
import { Check, X } from "lucide-react";
import { MODEL_OPTIONS } from "../config";

export function ModelDialog({ model, provider, onClose, onSelect }: {
  model: string;
  provider: string;
  onClose: () => void;
  onSelect: (model: string) => Promise<boolean>;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const titleId = useId();
  const [selected, setSelected] = useState(model);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const options = MODEL_OPTIONS.filter(option => option.provider === provider);

  useEffect(() => {
    const element = dialog.current;
    element?.showModal();
    return () => element?.close();
  }, []);

  const apply = async () => {
    setSaving(true);
    setError("");
    try {
      if (await onSelect(selected)) onClose();
      else setError("Could not update the session model. Check the error shown in the app and try again.");
    } finally {
      setSaving(false);
    }
  };

  return (
    <dialog ref={dialog} className="settings-dialog model-dialog"
      aria-labelledby={titleId}
      onCancel={(event) => { event.preventDefault(); if (!saving) onClose(); }}
      onClick={(event) => { if (event.target === dialog.current && !saving) onClose(); }}>
      <div className="dialog-heading">
        <div><span className="eyebrow">CURRENT SESSION</span><h2 id={titleId}>Model</h2></div>
        <button className="icon-button" onClick={onClose} aria-label="Close model dialog" disabled={saving}><X size={18} /></button>
      </div>
      <>
          <p>{provider} · {model}</p>
          <p>Choose a supported model for this session’s next queries.</p>
          {provider === "ollama" && <div className="settings-field">
            <label htmlFor="ollama-model-id">Ollama model ID</label>
            <input id="ollama-model-id" value={selected} maxLength={200} spellCheck={false}
              onChange={event => setSelected(event.target.value)} disabled={saving} />
            <small>Use the model name installed on your local Ollama server.</small>
          </div>}
          <p>Which model do you want to use for this session’s next queries? Earlier messages stay in the conversation.</p>
          {options.length === 0 ? <p>No model presets are available for {provider}.</p> : (
          <div className="model-dialog-options" role="radiogroup" aria-label="Available models">
            {options.map((option) => (
              <button type="button" role="radio" aria-checked={selected === option.id}
                className="model-dialog-option" key={option.id} disabled={saving}
                onClick={() => setSelected(option.id)}>
                <span><strong>{option.label}</strong><small>{option.id}</small></span>
                {selected === option.id && <Check size={16} aria-hidden="true" />}
              </button>
            ))}
          </div>)}
          {error && <p className="field-error" role="alert">{error}</p>}
          <div className="dialog-footer">
            <button className="secondary-button" onClick={onClose} disabled={saving}>Cancel</button>
            <button className="primary-button" onClick={() => void apply()} disabled={saving || selected === model}>
              {saving ? "Saving…" : "Use model"}
            </button>
          </div>
      </>
    </dialog>
  );
}
