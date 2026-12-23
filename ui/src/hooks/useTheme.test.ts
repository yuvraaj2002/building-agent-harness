// @vitest-environment jsdom
import { act, cleanup, renderHook } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { setTheme, useTheme } from "./useTheme";

beforeEach(() => {
  const values = new Map<string, string>();
  vi.stubGlobal("localStorage", {
    getItem: (key: string) => values.get(key) ?? null,
    setItem: (key: string, value: string) => values.set(key, value),
  });
});
afterEach(() => { cleanup(); vi.unstubAllGlobals(); vi.restoreAllMocks(); });

it("keeps mounted appearance controls synchronized", () => {
  document.documentElement.dataset.theme = "dark";
  const sidebar = renderHook(useTheme);
  const settings = renderHook(useTheme);
  act(() => settings.result.current.setTheme("light"));
  expect(sidebar.result.current.theme).toBe("light");
  expect(settings.result.current.theme).toBe("light");
  expect(localStorage.getItem("harness.theme")).toBe("light");
  act(() => setTheme("dark"));
  expect(sidebar.result.current.theme).toBe("dark");
  expect(settings.result.current.theme).toBe("dark");
});

it("updates mounted controls after another window changes appearance", () => {
  document.documentElement.dataset.theme = "dark";
  const control = renderHook(useTheme);
  act(() => window.dispatchEvent(new StorageEvent("storage", { key: "harness.theme", newValue: "light" })));
  expect(control.result.current.theme).toBe("light");
  expect(document.documentElement.style.colorScheme).toBe("light");
});
