import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "vitest";
import vm from "node:vm";
import { setTheme } from "../src/hooks/useTheme.ts";

const html = readFileSync(new URL("../index.html", import.meta.url), "utf8");
const bootstrap = html.match(/<script>([\s\S]*?)<\/script>/)[1];

function environment(saved, dark = false, blocked = false) {
  const meta = { setAttribute(key, value) { this[key] = value; } };
  const root = { dataset: {}, style: {} };
  const storage = new Map(saved ? [["harness.theme", saved]] : []);
  return {
    document: { documentElement: root, querySelector: () => meta },
    localStorage: {
      getItem: key => { if (blocked) throw new Error("Storage blocked"); return storage.get(key); },
      setItem: (key, value) => { if (blocked) throw new Error("Storage blocked"); storage.set(key, value); },
    },
    window: { matchMedia: () => ({ matches: dark }) },
    storage,
  };
}

for (const [saved, systemDark, expected] of [
  ["light", true, "light"], ["dark", false, "dark"],
  [undefined, true, "dark"], [undefined, false, "light"], ["invalid", false, "light"],
]) {
  test(`startup theme: saved=${saved}, systemDark=${systemDark}`, () => {
    const env = environment(saved, systemDark);
    vm.runInNewContext(bootstrap, env);
    assert.equal(env.document.documentElement.dataset.theme, expected);
    assert.equal(env.document.documentElement.style.colorScheme, expected);
    assert.equal(env.document.querySelector().content, expected === "dark" ? "#111111" : "#ffffff");
  });
}

test("startup uses system theme when storage is blocked", () => {
  const env = environment(undefined, true, true);
  vm.runInNewContext(bootstrap, env);
  assert.equal(env.document.documentElement.dataset.theme, "dark");
});

for (const blocked of [false, true]) {
  test(`theme selection updates UI and notifies subscribers with storage blocked=${blocked}`, () => {
    const env = environment(undefined, false, blocked);
    const events = [];
    env.window.dispatchEvent = event => events.push(event.type);
    const originals = Object.fromEntries(["document", "localStorage", "window"].map(key => [key, Object.getOwnPropertyDescriptor(globalThis, key)]));
    try {
      for (const key of Object.keys(originals)) Object.defineProperty(globalThis, key, { configurable: true, value: env[key] });
      setTheme("light");
      assert.equal(env.document.documentElement.dataset.theme, "light");
      assert.equal(env.document.documentElement.style.colorScheme, "light");
      assert.equal(env.document.querySelector().content, "#ffffff");
      if (!blocked) assert.equal(env.storage.get("harness.theme"), "light");
      assert.deepEqual(events, ["harness:theme"]);
    } finally {
      for (const [key, descriptor] of Object.entries(originals)) {
        if (descriptor) Object.defineProperty(globalThis, key, descriptor);
        else delete globalThis[key];
      }
    }
  });
}
