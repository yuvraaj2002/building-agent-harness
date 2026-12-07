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
  maxSteps: number;
  maxRunSeconds: number;
}
export function readPreferences(): Preferences {
  const defaults = {
    repo: DEFAULT_REPO,
    model: DEFAULT_MODEL,
    maxSteps: 20,
    maxRunSeconds: 300,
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
      maxSteps:
        Number.isInteger(value.maxSteps) && value.maxSteps > 0
          ? value.maxSteps
          : 20,
      maxRunSeconds:
        Number.isFinite(value.maxRunSeconds) && value.maxRunSeconds > 0
          ? value.maxRunSeconds
          : 300,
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
