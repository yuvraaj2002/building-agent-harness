import { useSyncExternalStore } from "react";

export type Theme = "light" | "dark";
const CHANGE_EVENT = "harness:theme";

function applyTheme(theme: Theme) {
  document.documentElement.dataset.theme = theme;
  document.documentElement.style.colorScheme = theme;
  document.querySelector('meta[name="theme-color"]')?.setAttribute("content", theme === "dark" ? "#111111" : "#ffffff");
}

export function setTheme(theme: Theme): void {
  applyTheme(theme);
  try { localStorage.setItem("harness.theme", theme); } catch { /* Theme remains usable without storage. */ }
  window.dispatchEvent(new Event(CHANGE_EVENT));
}

function subscribe(onChange: () => void) {
  const storageChanged = (event: StorageEvent) => {
    if (event.key !== "harness.theme") return;
    const theme = event.newValue === "light" || event.newValue === "dark" ? event.newValue
      : window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
    applyTheme(theme);
    onChange();
  };
  window.addEventListener(CHANGE_EVENT, onChange);
  window.addEventListener("storage", storageChanged);
  return () => {
    window.removeEventListener(CHANGE_EVENT, onChange);
    window.removeEventListener("storage", storageChanged);
  };
}

export function useTheme() {
  const theme = useSyncExternalStore(subscribe,
    () => document.documentElement.dataset.theme === "light" ? "light" as const : "dark" as const,
    () => "dark" as Theme);
  return { theme, setTheme };
}
