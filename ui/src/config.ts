export const DEFAULT_MODEL =
  (import.meta.env.VITE_HARNESS_MODEL as string | undefined)?.trim() ||
  "qwen3:4b";
export const MODEL_OPTIONS = [
  { id: "qwen3:4b", label: "Qwen 3 · 4B" },
  {
    id: "LiquidAI/lfm2.5-1.2b-instruct:latest",
    label: "LiquidAI LFM 2.5 · 1.2B",
  },
];
export const DEFAULT_REPO = "fixtures/calculator";
export const TOOLS = ["list_files", "read_file", "search_files", "git_diff"];
export interface Preferences {
  repo: string;
  model: string;
}
export function readPreferences(): Preferences {
  const defaults = {
    repo: DEFAULT_REPO,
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
        typeof value.model === "string" && value.model.trim()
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
