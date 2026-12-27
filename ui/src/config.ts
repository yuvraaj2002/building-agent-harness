export type ProviderId = "deepseek" | "openrouter" | "groq" | "ollama";
export const DEFAULT_PROVIDER: ProviderId = "openrouter";
export const DEFAULT_MODEL = "openrouter/free";

export interface CatalogModel {
  provider: ProviderId;
  modelId: string;
  displayName: string;
  available: boolean;
  configured: boolean;
  capabilities: string[];
  status: "available" | "not_configured" | "offline" | "unavailable";
  contextWindow?: number;
  contextWindowSource?: string;
}
export interface CatalogProvider {
  provider: ProviderId;
  displayName: string;
  configured: boolean;
  available: boolean;
  status: "available" | "not_configured" | "offline" | "unavailable";
  models: CatalogModel[];
}
export interface ModelCatalog {
  providers: CatalogProvider[];
}

// Used only while the backend catalog is loading or unreachable.
export const STATIC_MODEL_CATALOG: ModelCatalog = {
  providers: [
    { provider: "openrouter", displayName: "OpenRouter", configured: false, available: false, status: "not_configured", models: [{ provider: "openrouter", modelId: DEFAULT_MODEL, displayName: "OpenRouter Free", available: false, configured: false, capabilities: ["chat", "tools"], status: "not_configured" }] },
    { provider: "deepseek", displayName: "DeepSeek", configured: false, available: false, status: "not_configured", models: [{ provider: "deepseek", modelId: "deepseek-flash", displayName: "DeepSeek Flash", available: false, configured: false, capabilities: ["chat", "tools"], status: "not_configured" }] },
    { provider: "groq", displayName: "Groq", configured: false, available: false, status: "not_configured", models: [
      { provider: "groq", modelId: "openai/gpt-oss-20b", displayName: "GPT-OSS 20B", available: false, configured: false, capabilities: ["chat", "tools"], status: "not_configured" },
      { provider: "groq", modelId: "openai/gpt-oss-120b", displayName: "GPT-OSS 120B", available: false, configured: false, capabilities: ["chat", "tools"], status: "not_configured" },
    ] },
    { provider: "ollama", displayName: "Ollama", configured: false, available: false, status: "not_configured", models: [{ provider: "ollama", modelId: "llama3.2", displayName: "Llama 3.2", available: false, configured: false, capabilities: ["chat", "tools"], status: "not_configured" }] },
  ],
};

export const MODEL_OPTIONS = STATIC_MODEL_CATALOG.providers.flatMap((provider) =>
  provider.models.map((model) => ({ id: model.modelId, label: model.displayName, provider: model.provider })),
);
// The settings API does not expose a tool catalog. Include stored names as well as these built-ins in the editor.
export const BUILTIN_TOOL_NAMES = [
  "apply_patch", "git_diff", "git_log", "git_show", "git_status",
  "glob_files", "list_files", "read_files", "search_files",
];
export interface Preferences {
  repo: string;
  model: string;
  provider: ProviderId;
}
export function readPreferences(): Preferences {
  const defaults = { repo: "", model: DEFAULT_MODEL, provider: DEFAULT_PROVIDER };
  try {
    const value = JSON.parse(localStorage.getItem("harness.preferences") || "{}");
    const provider = ["deepseek", "openrouter", "groq", "ollama"].includes(value.provider)
      ? value.provider as ProviderId
      : MODEL_OPTIONS.find((option) => option.id === value.model)?.provider ?? DEFAULT_PROVIDER;
    return {
      repo: typeof value.repo === "string" && value.repo.trim() ? value.repo : defaults.repo,
      model: typeof value.model === "string" && value.model.trim() ? value.model : defaults.model,
      provider,
    };
  } catch {
    return defaults;
  }
}
let counter = 0;
export function uid(prefix = "m") {
  return `${prefix}_${Date.now().toString(36)}_${++counter}`;
}
export function repoName(path: string) {
  return path.replace(/\/+$/, "").split("/").pop() || "Workspace";
}
