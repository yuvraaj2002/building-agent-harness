export const DEFAULT_PROVIDER = "deepseek";
export const DEFAULT_MODEL = "deepseek-flash";
export const GROQ_MODELS = [
  { id: "openai/gpt-oss-20b", label: "GPT-OSS 20B", provider: "groq" },
  { id: "openai/gpt-oss-120b", label: "GPT-OSS 120B", provider: "groq" },
] as const;

export const MODEL_OPTIONS = [
  {
    id: "deepseek-flash",
    label: "DeepSeek Flash",
    provider: "deepseek",
  },
  ...GROQ_MODELS,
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
    return {
      repo:
        typeof value.repo === "string" && value.repo.trim()
          ? value.repo
          : defaults.repo,
      model:
        typeof value.model === "string" && MODEL_OPTIONS.some((option) => option.id === value.model)
          ? value.model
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
