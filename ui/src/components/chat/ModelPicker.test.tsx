// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { ModelCatalog } from "../../config";
import { ModelPicker } from "./ModelPicker";

afterEach(cleanup);

const CATALOG: ModelCatalog = {
  providers: [
    {
      provider: "openrouter",
      displayName: "OpenRouter",
      configured: true,
      available: true,
      status: "available",
      models: [
        {
          provider: "openrouter",
          modelId: "openrouter/free",
          displayName: "OpenRouter Free",
          available: true,
          configured: true,
          capabilities: [],
          status: "available",
          contextWindow: 128_000,
        },
        {
          provider: "openrouter",
          modelId: "anthropic/claude-sonnet-4",
          displayName: "Claude Sonnet 4",
          available: true,
          configured: true,
          capabilities: ["reasoning"],
          status: "available",
          contextWindow: 200_000,
        },
      ],
    },
    {
      provider: "ollama",
      displayName: "Ollama",
      configured: false,
      available: false,
      status: "not_configured",
      models: [
        {
          provider: "ollama",
          modelId: "llama3.2",
          displayName: "Llama 3.2",
          available: false,
          configured: false,
          capabilities: [],
          status: "not_configured",
          contextWindow: 128_000,
        },
      ],
    },
  ],
};

describe("ModelPicker", () => {
  it("shows providers first and drills into a provider's models with back navigation", async () => {
    const onClose = vi.fn();
    const onSelect = vi.fn(async () => true);

    render(
      <ModelPicker
        model="openrouter/free"
        provider="openrouter"
        catalog={CATALOG}
        onClose={onClose}
        onSelect={onSelect}
      />,
    );

    // Top level shows providers, not individual models
    expect(screen.getByText("OpenRouter")).toBeTruthy();
    expect(screen.getByText("2 models")).toBeTruthy();
    expect(screen.getByText("Ollama")).toBeTruthy();
    expect(screen.getByText("1 model")).toBeTruthy();
    expect(screen.queryByRole("radio", { name: /Claude Sonnet 4/i })).toBeNull();

    // Clicking a provider opens its models
    fireEvent.click(screen.getByRole("button", { name: /OpenRouter/i }));
    expect(screen.getByRole("radio", { name: /OpenRouter Free/i })).toBeTruthy();
    expect(screen.getByRole("radio", { name: /Claude Sonnet 4/i })).toBeTruthy();
    expect(screen.queryByText("Llama 3.2")).toBeNull();

    // Back button returns to providers list
    fireEvent.click(screen.getByRole("button", { name: /Back to providers/i }));
    expect(screen.getByText("Ollama")).toBeTruthy();
    expect(screen.queryByRole("radio", { name: /Claude Sonnet 4/i })).toBeNull();

    // Selecting a model calls onSelect and closes
    fireEvent.click(screen.getByRole("button", { name: /OpenRouter/i }));
    fireEvent.click(screen.getByRole("radio", { name: /Claude Sonnet 4/i }));
    await waitFor(() => {
      expect(onSelect).toHaveBeenCalledWith("anthropic/claude-sonnet-4", "openrouter");
      expect(onClose).toHaveBeenCalledTimes(1);
    });
  });

  it("supports global search from the providers view and scoped search inside a provider", () => {
    render(
      <ModelPicker
        model="openrouter/free"
        provider="openrouter"
        catalog={CATALOG}
        onClose={() => {}}
        onSelect={async () => true}
      />,
    );

    // Global search from top-level providers view finds models across providers
    const search = screen.getByRole("searchbox");
    fireEvent.change(search, { target: { value: "llama" } });
    expect(screen.getByRole("radio", { name: /Llama 3.2/i })).toBeTruthy();
    expect(screen.queryByRole("radio", { name: /Claude Sonnet 4/i })).toBeNull();

    // Clearing search returns to providers list
    fireEvent.change(search, { target: { value: "" } });
    expect(screen.getByText("OpenRouter")).toBeTruthy();
    expect(screen.queryByRole("radio", { name: /Llama 3.2/i })).toBeNull();

    // Inside a provider, search only filters that provider's models
    fireEvent.click(screen.getByRole("button", { name: /OpenRouter/i }));
    fireEvent.change(screen.getByRole("searchbox"), { target: { value: "sonnet" } });
    expect(screen.getByRole("radio", { name: /Claude Sonnet 4/i })).toBeTruthy();
    expect(screen.queryByRole("radio", { name: /OpenRouter Free/i })).toBeNull();
  });
});
