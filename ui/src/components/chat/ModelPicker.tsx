import { useEffect, useRef, useState } from "react";
import { Bot, Check, ChevronLeft, ChevronRight, Search, X } from "lucide-react";
import type { CatalogModel, CatalogProvider, ModelCatalog } from "../../config";

const SVG_PROVIDERS = new Set(["claude", "openai", "groq"]);

function formatContextWindow(tokens?: number): string | null {
  if (!tokens || tokens <= 0) return null;
  if (tokens >= 1_000_000) {
    const millions = tokens / 1_000_000;
    return `${Number.isInteger(millions) ? millions : millions.toFixed(1)}M`;
  }
  if (tokens >= 1_000) return `${Math.round(tokens / 1_000)}k`;
  return String(tokens);
}

export function ProviderLogo({ provider }: { provider: string }) {
  const [missing, setMissing] = useState(false);

  if (provider === "groq") {
    return (
      <svg
        className="model-provider-logo model-provider-logo-groq"
        viewBox="0 0 24 24"
        fill="none"
        aria-hidden="true"
      >
        <path
          d="M12.0358 2.0003C8.18281 1.9653 5.03581 5.0003 4.99981 8.7813C4.96481 12.5633 8.05481 15.6533 11.9078 15.6883H14.3278V13.1223H12.0358C9.62881 13.1503 7.65581 11.2563 7.62781 8.8923C7.59881 6.5303 9.52881 4.5943 11.9358 4.5663H12.0358C14.4428 4.5663 16.3938 6.4813 16.4008 8.8443V15.1493C16.4008 17.4913 14.4568 19.3993 12.0778 19.4283C10.9427 19.4203 9.85509 18.9713 9.04481 18.1763L7.19381 19.9943C8.4854 21.2631 10.2184 21.9821 12.0288 22.0003H12.1208C15.9238 21.9443 18.9788 18.9173 18.9998 15.1843V8.6843C18.9068 4.9633 15.8168 2.0003 12.0358 2.0003Z"
          fill="#F55036"
        />
      </svg>
    );
  }

  if (provider === "openrouter") {
    return (
      <span
        className="model-provider-logo model-provider-logo-openrouter"
        aria-hidden="true"
      />
    );
  }

  if (missing) {
    return (
      <span className="provider-logo-fallback" aria-hidden="true">
        <Bot size={16} />
      </span>
    );
  }

  const ext = SVG_PROVIDERS.has(provider) ? "svg" : "png";
  return (
    <img
      className={`model-provider-logo model-provider-logo-${provider}`}
      src={`/providers/${provider}.${ext}`}
      alt=""
      onError={() => setMissing(true)}
    />
  );
}

export function ModelPicker({ model, provider, catalog, onClose, onSelect }: {
  model: string;
  provider: string;
  catalog: ModelCatalog;
  onClose: () => void;
  onSelect: (model: string, provider: string) => Promise<boolean>;
}) {
  const picker = useRef<HTMLDivElement>(null);
  const [selected, setSelected] = useState(model);
  const [selectedProvider, setSelectedProvider] = useState(provider);
  const [activeProviderId, setActiveProviderId] = useState<string | null>(null);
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

  const activeProvider: CatalogProvider | null = activeProviderId
    ? catalog.providers.find((p) => p.provider === activeProviderId) ?? null
    : null;

  const choose = async (nextModel: string, nextProvider = provider) => {
    setSelected(nextModel);
    setSelectedProvider(nextProvider);
    setSaving(true);
    setError("");
    try {
      if (await onSelect(nextModel, nextProvider)) onClose();
      else setError("Could not update the session model. Check the error shown in the app and try again.");
    } finally {
      setSaving(false);
    }
  };

  const applyManual = async () => {
    if (selected === model && selectedProvider === "ollama") return;
    await choose(selected, "ollama");
  };

  const openProvider = (providerId: string) => {
    setActiveProviderId(providerId);
    setQuery("");
  };

  const goBackToProviders = () => {
    setActiveProviderId(null);
    setQuery("");
  };

  const normalizedQuery = query.trim().toLowerCase();

  const getStatusLabel = (status: CatalogProvider["status"]) =>
    status === "not_configured"
      ? "Setup required"
      : status === "offline" || status === "unavailable"
        ? "Unavailable"
        : "";

  const renderModelOption = (option: CatalogModel) => {
    const selectable = option.available || (option.provider === "ollama" && option.configured === false);
    const isSelected = selected === option.modelId && selectedProvider === option.provider;
    const contextLabel = formatContextWindow(option.contextWindow);
    const state = getStatusLabel(option.status);
    return (
      <button
        type="button"
        role="radio"
        aria-checked={isSelected}
        className="model-dialog-option"
        key={`${option.provider}:${option.modelId}`}
        disabled={saving || !selectable}
        onClick={() => void choose(option.modelId, option.provider)}
      >
        <ProviderLogo provider={option.provider} />
        <span className="model-option-copy">
          <strong>{option.displayName}</strong>
          <small>{option.modelId}</small>
        </span>
        <span className="model-option-meta">
          {contextLabel && <span className="model-option-badge" title={`${option.contextWindow?.toLocaleString()} token context`}>{contextLabel}</span>}
          {option.capabilities.includes("reasoning") && <span className="model-option-badge model-option-badge-reasoning">Max</span>}
          {isSelected
            ? <span className="model-option-check"><Check size={15} aria-hidden="true" /></span>
            : state && <span className="model-option-state">{state}</span>}
        </span>
      </button>
    );
  };

  const filteredProviders = normalizedQuery
    ? catalog.providers
      .map((providerCatalog) => ({
        ...providerCatalog,
        models: providerCatalog.models.filter((option) =>
          `${providerCatalog.displayName} ${option.displayName} ${option.modelId}`
            .toLowerCase()
            .includes(normalizedQuery),
        ),
      }))
      .filter((providerCatalog) => providerCatalog.models.length > 0)
    : [];

  const activeProviderModels = activeProvider
    ? activeProvider.models.filter((option) =>
      `${option.displayName} ${option.modelId}`.toLowerCase().includes(normalizedQuery),
    )
    : [];

  return (
    <div ref={picker} className="model-picker" role="region" aria-label="Choose model">
      <div className="model-picker-heading">
        <div className="model-picker-title">
          {activeProvider ? (
            <div className="model-picker-nav">
              <button
                type="button"
                className="model-picker-back"
                onClick={goBackToProviders}
                aria-label="Back to providers"
                disabled={saving}
              >
                <ChevronLeft size={15} aria-hidden="true" />
                <span>Providers</span>
              </button>
              <span className="model-picker-nav-sep" aria-hidden="true">/</span>
              <span className="model-picker-nav-provider">
                <ProviderLogo provider={activeProvider.provider} />
                <strong>{activeProvider.displayName}</strong>
              </span>
            </div>
          ) : (
            <strong>Providers</strong>
          )}
          <small className="model-picker-current">
            <ProviderLogo provider={provider} />
            <span>{provider} · {model}</span>
          </small>
        </div>
        <button type="button" className="icon-button" onClick={onClose} aria-label="Close model picker" disabled={saving}>
          <X size={16} />
        </button>
      </div>

      <div className="model-picker-search-wrap">
        <Search size={14} className="model-picker-search-icon" aria-hidden="true" />
        <input
          className="model-picker-search"
          type="search"
          value={query}
          autoFocus
          placeholder={activeProvider ? `Search ${activeProvider.displayName} models…` : "Search all models or providers…"}
          aria-label={activeProvider ? `Search ${activeProvider.displayName} models` : "Search models"}
          onChange={event => setQuery(event.target.value)}
          disabled={saving}
        />
      </div>

      {(activeProvider?.provider === "ollama" || (!activeProvider && provider === "ollama" && !normalizedQuery)) && (
        <div className="model-picker-manual">
          <label htmlFor="ollama-model-id">Ollama model ID</label>
          <div>
            <input
              id="ollama-model-id"
              value={selected}
              maxLength={200}
              spellCheck={false}
              onChange={event => setSelected(event.target.value)}
              disabled={saving}
            />
            <button
              type="button"
              className="primary-button"
              onClick={() => void applyManual()}
              disabled={saving || (selected === model && provider === "ollama")}
            >
              Use
            </button>
          </div>
        </div>
      )}

      <div className="model-dialog-options" role="group" aria-label={activeProvider ? `${activeProvider.displayName} models` : "Providers"}>
        {activeProvider ? (
          activeProviderModels.length === 0 ? (
            <p className="model-picker-empty">
              {normalizedQuery
                ? `No ${activeProvider.displayName} models match “${query.trim()}”.`
                : `No models available for ${activeProvider.displayName}.`}
            </p>
          ) : (
            <div className="model-provider-list">
              {activeProviderModels.map(renderModelOption)}
            </div>
          )
        ) : normalizedQuery ? (
          filteredProviders.length === 0 ? (
            <p className="model-picker-empty">No models match “{query.trim()}”.</p>
          ) : (
            filteredProviders.map((providerCatalog) => {
              const groupStatus = getStatusLabel(providerCatalog.status);
              return (
                <section className="model-provider-group" key={providerCatalog.provider}>
                  <h3>
                    <ProviderLogo provider={providerCatalog.provider} />
                    <span>{providerCatalog.displayName}</span>
                    {groupStatus && <small className="model-provider-status">{groupStatus}</small>}
                  </h3>
                  <div className="model-provider-list">
                    {providerCatalog.models.map(renderModelOption)}
                  </div>
                </section>
              );
            })
          )
        ) : catalog.providers.length === 0 ? (
          <p className="model-picker-empty">No providers available.</p>
        ) : (
          <div className="model-provider-list">
            {catalog.providers.map((providerCatalog) => {
              const groupStatus = getStatusLabel(providerCatalog.status);
              const isCurrentProvider = providerCatalog.provider === provider;
              const modelCount = providerCatalog.models.length;
              return (
                <button
                  type="button"
                  key={providerCatalog.provider}
                  className="model-provider-row"
                  aria-current={isCurrentProvider ? "true" : undefined}
                  disabled={saving}
                  onClick={() => openProvider(providerCatalog.provider)}
                >
                  <ProviderLogo provider={providerCatalog.provider} />
                  <span className="model-provider-row-copy">
                    <strong>{providerCatalog.displayName}</strong>
                    <small>{modelCount} {modelCount === 1 ? "model" : "models"}</small>
                  </span>
                  <span className="model-provider-row-meta">
                    {groupStatus && <span className="model-provider-status">{groupStatus}</span>}
                    {isCurrentProvider && <span className="model-option-badge">Active</span>}
                    <ChevronRight size={15} className="model-provider-chevron" aria-hidden="true" />
                  </span>
                </button>
              );
            })}
          </div>
        )}
      </div>

      {error && <p className="field-error" role="alert">{error}</p>}
    </div>
  );
}
