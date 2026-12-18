export const DEFAULT_PROVIDER = "openrouter";
export const DEFAULT_MODEL = "openrouter/free";
export const OLLAMA_MODELS = [
  { id: "llama3.2", label: "Llama 3.2", provider: "ollama" },
] as const;
export const GROQ_MODELS = [
  { id: "openai/gpt-oss-20b", label: "GPT-OSS 20B", provider: "groq" },
  { id: "openai/gpt-oss-120b", label: "GPT-OSS 120B", provider: "groq" },
] as const;

export const MODEL_OPTIONS = [
  {
    id: "openrouter/free",
    label: "OpenRouter Free",
    provider: "openrouter",
  },
  {
    id: "deepseek-flash",
    label: "DeepSeek Flash",
    provider: "deepseek",
  },
  ...GROQ_MODELS,
  ...OLLAMA_MODELS,
];
export const TOOLS = ["list_files", "read_file", "search_files", "git_diff"];
export interface Preferences {
  repo: string;
  model: string;
}
export function readPreferences(): Preferences {
  const defaults = {
    repo: "",
    model: DEFAULT_MODEL,
  };
  try {
    const value = JSON.parse(
      localStorage.getItem("harness.preferences") || "{}",
    );
    const savedModel = value.model === "deepseek-flash" ? DEFAULT_MODEL : value.model;
    return {
      repo:
        typeof value.repo === "string" && value.repo.trim()
          ? value.repo
          : defaults.repo,
      model:
        typeof savedModel === "string" && MODEL_OPTIONS.some((option) => option.id === savedModel)
          ? savedModel
          : defaults.model,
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
