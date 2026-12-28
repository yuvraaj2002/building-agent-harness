// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { WorkspaceSettingsPanel } from "./WorkspaceSettingsPanel";
import { getWorkspaceSettings, getSessionSettings, saveSessionSettings, saveWorkspaceSettings } from "../api/client";

vi.mock("../api/client", () => ({
  getWorkspaceSettings: vi.fn(), getSessionSettings: vi.fn(), saveSessionSettings: vi.fn(),
  registerWorkspace: vi.fn(), saveWorkspaceSettings: vi.fn(),
}));
const defaults = {
  agent: { max_steps: 20, max_run_seconds: 120 },
  disabled_tools: [],
  tool_approval: { mode: "never" as const, tools: [] },
  compaction_threshold_ratio: 0.8,
  tail_preservation_ratio: 0.2,
};
const onRegister = vi.fn();
beforeEach(() => {
  vi.mocked(getWorkspaceSettings).mockResolvedValue(defaults);
  vi.mocked(getSessionSettings).mockResolvedValue({
    overrides: { provider: "ollama", model: "example", agent: { max_steps: 5 } },
    effective: { ...defaults, agent: { ...defaults.agent, max_steps: 5 } },
  });
  vi.mocked(saveSessionSettings).mockImplementation(async (_id, value) => value);
  vi.mocked(saveWorkspaceSettings).mockImplementation(async (_id, value) => value);
});
afterEach(() => { cleanup(); vi.clearAllMocks(); });

it("saves only selected overrides and preserves the session model", async () => {
  render(<WorkspaceSettingsPanel workspacePath="/repo" workspaceId="w" sessionId="s" onRegister={onRegister} />);
  const steps = await screen.findByRole("textbox", { name: "Maximum steps" });
  fireEvent.change(steps, { target: { value: "8" } });
  expect((screen.getByRole("textbox", { name: "Maximum run time" }) as HTMLInputElement).disabled).toBe(true);
  expect(screen.queryByRole("combobox")).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "Save changes" }));
  await waitFor(() => expect(saveSessionSettings).toHaveBeenCalledWith("s", {
    provider: "ollama", model: "example", agent: { max_steps: 8 },
  }));
});

it("removes an override to restore workspace inheritance", async () => {
  render(<WorkspaceSettingsPanel workspacePath="/repo" workspaceId="w" sessionId="s" onRegister={onRegister} />);
  fireEvent.click(await screen.findByRole("checkbox", { name: "Override max_steps" }));
  expect((screen.getByRole("textbox", { name: "Maximum steps" }) as HTMLInputElement).value).toBe("20");
  fireEvent.click(screen.getByRole("button", { name: "Save changes" }));
  await waitFor(() => expect(saveSessionSettings).toHaveBeenCalledWith("s", { provider: "ollama", model: "example" }));
});

it("prevents session edits during an active run", async () => {
  render(<WorkspaceSettingsPanel workspacePath="/repo" workspaceId="w" sessionId="s" running onRegister={onRegister} />);
  const steps = await screen.findByRole("textbox", { name: "Maximum steps" });
  expect((steps as HTMLInputElement).disabled).toBe(true);
  expect((screen.getByRole("checkbox", { name: "Override max_steps" }) as HTMLInputElement).disabled).toBe(true);
});

it("displays, validates, resets, and saves compaction ratios in workspace settings", async () => {
  render(<WorkspaceSettingsPanel workspacePath="/repo" workspaceId="w" onRegister={onRegister} />);
  const threshold = await screen.findByRole("spinbutton", { name: "Compaction threshold ratio" }) as HTMLInputElement;
  const tail = screen.getByRole("spinbutton", { name: "Tail preservation ratio" }) as HTMLInputElement;
  expect(threshold.value).toBe("0.8");
  expect(tail.value).toBe("0.2");

  const saveButton = screen.getByRole("button", { name: "Save changes" }) as HTMLButtonElement;
  const resetButton = screen.getByRole("button", { name: "Reset" }) as HTMLButtonElement;
  expect(saveButton.disabled).toBe(true);

  fireEvent.change(threshold, { target: { value: "0" } });
  expect(threshold.getAttribute("aria-invalid")).toBe("true");
  expect(saveButton.disabled).toBe(true);
  expect(resetButton.disabled).toBe(false);

  fireEvent.click(resetButton);
  expect(threshold.value).toBe("0.8");
  expect(saveButton.disabled).toBe(true);

  fireEvent.change(threshold, { target: { value: "0.75" } });
  fireEvent.change(tail, { target: { value: "0.15" } });
  expect(saveButton.disabled).toBe(false);
  fireEvent.click(saveButton);

  await waitFor(() => expect(saveWorkspaceSettings).toHaveBeenCalledWith("w", {
    agent: { max_steps: 20, max_run_seconds: 120 },
    disabled_tools: [],
    tool_approval: { mode: "never", tools: [] },
    compaction_threshold_ratio: 0.75,
    tail_preservation_ratio: 0.15,
    max_tool_output_chars: 12000,
  }));
});

it("allows overriding compaction ratios in session settings", async () => {
  render(<WorkspaceSettingsPanel workspacePath="/repo" workspaceId="w" sessionId="s" onRegister={onRegister} />);
  const overrideThreshold = await screen.findByRole("checkbox", { name: "Override compaction_threshold_ratio" });
  const threshold = screen.getByRole("spinbutton", { name: "Compaction threshold ratio" }) as HTMLInputElement;
  expect(threshold.disabled).toBe(true);

  fireEvent.click(overrideThreshold);
  expect(threshold.disabled).toBe(false);
  fireEvent.change(threshold, { target: { value: "0.9" } });
  fireEvent.click(screen.getByRole("button", { name: "Save changes" }));

  await waitFor(() => expect(saveSessionSettings).toHaveBeenCalledWith("s", {
    provider: "ollama",
    model: "example",
    agent: { max_steps: 5 },
    compaction_threshold_ratio: 0.9,
  }));
});

it("displays, validates, resets, and saves max_tool_output_chars in workspace settings", async () => {
  render(<WorkspaceSettingsPanel workspacePath="/repo" workspaceId="w" onRegister={onRegister} />);
  const outputLimit = await screen.findByRole("textbox", { name: "Tool output limit" }) as HTMLInputElement;
  expect(outputLimit.value).toBe("12000");

  const saveButton = screen.getByRole("button", { name: "Save changes" }) as HTMLButtonElement;
  const resetButton = screen.getByRole("button", { name: "Reset" }) as HTMLButtonElement;
  expect(saveButton.disabled).toBe(true);

  fireEvent.change(outputLimit, { target: { value: "100" } });
  expect(outputLimit.getAttribute("aria-invalid")).toBe("true");
  expect(saveButton.disabled).toBe(true);
  expect(resetButton.disabled).toBe(false);

  fireEvent.click(resetButton);
  expect(outputLimit.value).toBe("12000");
  expect(saveButton.disabled).toBe(true);

  fireEvent.change(outputLimit, { target: { value: "24000" } });
  expect(saveButton.disabled).toBe(false);
  fireEvent.click(saveButton);

  await waitFor(() => expect(saveWorkspaceSettings).toHaveBeenCalledWith("w", {
    agent: { max_steps: 20, max_run_seconds: 120 },
    disabled_tools: [],
    tool_approval: { mode: "never", tools: [] },
    compaction_threshold_ratio: 0.8,
    tail_preservation_ratio: 0.2,
    max_tool_output_chars: 24000,
  }));
});

it("allows overriding max_tool_output_chars in session settings", async () => {
  render(<WorkspaceSettingsPanel workspacePath="/repo" workspaceId="w" sessionId="s" onRegister={onRegister} />);
  const overrideLimit = await screen.findByRole("checkbox", { name: "Override max_tool_output_chars" });
  const outputLimit = screen.getByRole("textbox", { name: "Tool output limit" }) as HTMLInputElement;
  expect(outputLimit.disabled).toBe(true);

  fireEvent.click(overrideLimit);
  expect(outputLimit.disabled).toBe(false);
  fireEvent.change(outputLimit, { target: { value: "4096" } });
  fireEvent.click(screen.getByRole("button", { name: "Save changes" }));

  await waitFor(() => expect(saveSessionSettings).toHaveBeenCalledWith("s", {
    provider: "ollama",
    model: "example",
    agent: { max_steps: 5 },
    max_tool_output_chars: 4096,
  }));
});
