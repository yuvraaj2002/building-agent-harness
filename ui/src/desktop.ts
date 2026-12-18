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

export function installZoomShortcuts() {
  if (!isTauri()) return;
  let percent = 100;
  const handleKey = async (event: KeyboardEvent) => {
    if (!(event.metaKey || event.ctrlKey) || event.altKey) return;
    const key = event.key;
    if (!["+", "=", "-", "_", "0"].includes(key)) return;
    event.preventDefault();
    const delta = key === "-" || key === "_" ? -10 : 10;
    percent = key === "0" ? 100 : Math.max(50, Math.min(200, percent + delta));
    try {
      const { getCurrentWebview } = await import("@tauri-apps/api/webview");
      await getCurrentWebview().setZoom(percent / 100);
      window.dispatchEvent(new CustomEvent("harness:zoom", { detail: percent }));
    } catch (error) {
      console.error("Could not adjust Harness zoom", error);
    }
  };
  window.addEventListener("keydown", handleKey, true);
  return () => window.removeEventListener("keydown", handleKey, true);
}
