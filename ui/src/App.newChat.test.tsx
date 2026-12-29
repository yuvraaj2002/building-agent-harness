// @vitest-environment jsdom
import { describe, expect, it } from "vitest";
import { resolveInheritedModel } from "./App";
import { STATIC_MODEL_CATALOG, type ModelCatalog, type Preferences } from "./config";
import type { Session } from "./types";

function makeSession(overrides: Partial<Session>): Session {
  return {
    id: overrides.id ?? "sess-1",
    title: overrides.title ?? "Chat",
    workspace: overrides.workspace ?? "/repo/a",
    provider: overrides.provider ?? "",
    model: overrides.model ?? "",
    messages: overrides.messages ?? [],
    context: overrides.context ?? null,
    input_tokens: overrides.input_tokens ?? 0,
    output_tokens: overrides.output_tokens ?? 0,
    total_tokens: overrides.total_tokens ?? 0,
    updated_at: overrides.updated_at ?? 0,
  };
}

const defaultPrefs: Preferences = {
  repo: "/repo/a",
  provider: "deepseek",
  model: "deepseek-flash",
};

describe("resolveInheritedModel", () => {
  it("inherits the active session model when starting a new chat in the same workspace", () => {
    const active = makeSession({
      id: "sess-active",
      workspace: "/repo/a",
      provider: "ollama",
      model: "LiquidAI/lfm2.5-1.2b-instruct:latest",
    });
    const older = makeSession({
      id: "sess-older",
      workspace: "/repo/a",
      provider: "openrouter",
      model: "openrouter/free",
    });

    const result = resolveInheritedModel({
      targetWorkspace: "/repo/a",
      activeSession: active,
      sessions: [older, active],
      preferences: defaultPrefs,
      catalog: STATIC_MODEL_CATALOG,
    });

    expect(result).toEqual({
      provider: "ollama",
      model: "LiquidAI/lfm2.5-1.2b-instruct:latest",
    });
  });

  it("prefers the most recent session in the target workspace when active session is in another workspace", () => {
    const activeInB = makeSession({
      id: "sess-b",
      workspace: "/repo/b",
      provider: "groq",
      model: "openai/gpt-oss-20b",
    });
    const recentInA = makeSession({
      id: "sess-a",
      workspace: "/repo/a",
      provider: "ollama",
      model: "qwen2.5-coder:7b",
    });

    const result = resolveInheritedModel({
      targetWorkspace: "/repo/a",
      activeSession: activeInB,
      sessions: [activeInB, recentInA],
      preferences: defaultPrefs,
      catalog: STATIC_MODEL_CATALOG,
    });

    expect(result).toEqual({
      provider: "ollama",
      model: "qwen2.5-coder:7b",
    });
  });

  it("falls back to an available catalog model when preferences point to an unconfigured provider and no sessions exist", () => {
    const catalog: ModelCatalog = {
      providers: [
        ...STATIC_MODEL_CATALOG.providers.filter((p) => p.provider !== "ollama"),
        {
          provider: "ollama",
          displayName: "Ollama",
          configured: true,
          available: true,
          status: "available",
          models: [
            {
              provider: "ollama",
              modelId: "LiquidAI/lfm2.5-1.2b-instruct:latest",
              displayName: "LFM 2.5 1.2B",
              available: true,
              configured: true,
              capabilities: ["chat", "tools"],
              status: "available",
            },
          ],
        },
      ],
    };

    const result = resolveInheritedModel({
      targetWorkspace: "/repo/a",
      activeSession: undefined,
      sessions: [],
      preferences: defaultPrefs,
      catalog,
    });

    expect(result).toEqual({
      provider: "ollama",
      model: "LiquidAI/lfm2.5-1.2b-instruct:latest",
    });
  });
});
