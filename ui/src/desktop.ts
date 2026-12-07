/** True when this page is the Tauri webview, not the browser dev server. */
export function isTauri(): boolean {
  return typeof window !== "undefined" && "__TAURI_INTERNALS__" in window;
}

/** Open the macOS folder panel and return the chosen directory path. */
export async function pickWorkspaceDirectory(): Promise<string | null> {
  const { open } = await import("@tauri-apps/plugin-dialog");
  const selected = await open({
    directory: true,
    multiple: false,
    title: "Choose workspace",
  });
  return typeof selected === "string" ? selected : null;
}
