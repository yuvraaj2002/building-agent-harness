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
  expect((screen.getByRole("checkbox", { name: "Override max_run_seconds" }) as HTMLInputElement).checked).toBe(false);
  expect((screen.getByRole("textbox", { name: "Maximum run time" }) as HTMLInputElement).disabled).toBe(false);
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
    hot_tail_messages: 8,
    skill_sources: ["agents", "claude", "codex"],
  }));
});

it("allows overriding compaction ratios in session settings", async () => {
  render(<WorkspaceSettingsPanel workspacePath="/repo" workspaceId="w" sessionId="s" onRegister={onRegister} />);
  const overrideThreshold = await screen.findByRole("checkbox", { name: "Override compaction_threshold_ratio" }) as HTMLInputElement;
  const threshold = screen.getByRole("spinbutton", { name: "Compaction threshold ratio" }) as HTMLInputElement;
  expect(overrideThreshold.checked).toBe(false);
  expect(threshold.disabled).toBe(false);

  fireEvent.change(threshold, { target: { value: "0.9" } });
  expect(overrideThreshold.checked).toBe(true);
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
    hot_tail_messages: 8,
    skill_sources: ["agents", "claude", "codex"],
  }));
});

it("allows overriding max_tool_output_chars in session settings", async () => {
  render(<WorkspaceSettingsPanel workspacePath="/repo" workspaceId="w" sessionId="s" onRegister={onRegister} />);
  const overrideLimit = await screen.findByRole("checkbox", { name: "Override max_tool_output_chars" }) as HTMLInputElement;
  const outputLimit = screen.getByRole("textbox", { name: "Tool output limit" }) as HTMLInputElement;
  expect(overrideLimit.checked).toBe(false);
  expect(outputLimit.disabled).toBe(false);

  fireEvent.change(outputLimit, { target: { value: "4096" } });
  expect(overrideLimit.checked).toBe(true);
  fireEvent.click(screen.getByRole("button", { name: "Save changes" }));

  await waitFor(() => expect(saveSessionSettings).toHaveBeenCalledWith("s", {
    provider: "ollama",
    model: "example",
    agent: { max_steps: 5 },
    max_tool_output_chars: 4096,
  }));
});

it("displays, validates, resets, and saves hot_tail_messages in workspace settings", async () => {
  render(<WorkspaceSettingsPanel workspacePath="/repo" workspaceId="w" onRegister={onRegister} />);
  const hotTail = await screen.findByRole("textbox", { name: "Hot tail messages" }) as HTMLInputElement;
  expect(hotTail.value).toBe("8");
  expect(screen.getByText("msgs")).toBeTruthy();
  expect(screen.getByText("Recent messages kept unmasked before older tool outputs are pruned")).toBeTruthy();

  const saveButton = screen.getByRole("button", { name: "Save changes" }) as HTMLButtonElement;
  const resetButton = screen.getByRole("button", { name: "Reset" }) as HTMLButtonElement;
  expect(saveButton.disabled).toBe(true);

  for (const invalidValue of ["-1", "2.5", "4.0", "abc", ""]) {
    fireEvent.change(hotTail, { target: { value: invalidValue } });
    expect(hotTail.getAttribute("aria-invalid")).toBe("true");
    expect(saveButton.disabled).toBe(true);
    expect(resetButton.disabled).toBe(false);
  }

  fireEvent.click(resetButton);
  expect(hotTail.value).toBe("8");
  expect(hotTail.getAttribute("aria-invalid")).toBe("false");
  expect(saveButton.disabled).toBe(true);

  fireEvent.change(hotTail, { target: { value: "0" } });
  expect(hotTail.getAttribute("aria-invalid")).toBe("false");
  expect(saveButton.disabled).toBe(false);

  fireEvent.change(hotTail, { target: { value: "12" } });
  expect(saveButton.disabled).toBe(false);
  fireEvent.click(saveButton);

  await waitFor(() => expect(saveWorkspaceSettings).toHaveBeenCalledWith("w", {
    agent: { max_steps: 20, max_run_seconds: 120 },
    disabled_tools: [],
    tool_approval: { mode: "never", tools: [] },
    compaction_threshold_ratio: 0.8,
    tail_preservation_ratio: 0.2,
    max_tool_output_chars: 12000,
    hot_tail_messages: 12,
    skill_sources: ["agents", "claude", "codex"],
  }));
});

it("allows overriding and inheriting hot_tail_messages in session settings", async () => {
  render(<WorkspaceSettingsPanel workspacePath="/repo" workspaceId="w" sessionId="s" onRegister={onRegister} />);
  const overrideHotTail = await screen.findByRole("checkbox", { name: "Override hot_tail_messages" }) as HTMLInputElement;
  const hotTail = screen.getByRole("textbox", { name: "Hot tail messages" }) as HTMLInputElement;
  expect(overrideHotTail.checked).toBe(false);
  expect(hotTail.disabled).toBe(false);

  fireEvent.change(hotTail, { target: { value: "4" } });
  expect(overrideHotTail.checked).toBe(true);
  fireEvent.click(screen.getByRole("button", { name: "Save changes" }));

  await waitFor(() => expect(saveSessionSettings).toHaveBeenCalledWith("s", {
    provider: "ollama",
    model: "example",
    agent: { max_steps: 5 },
    hot_tail_messages: 4,
  }));

  cleanup();
  vi.mocked(getSessionSettings).mockResolvedValue({
    overrides: { provider: "ollama", model: "example", agent: { max_steps: 5 }, hot_tail_messages: 4 },
    effective: { ...defaults, agent: { ...defaults.agent, max_steps: 5 }, hot_tail_messages: 4 },
  });

  render(<WorkspaceSettingsPanel workspacePath="/repo" workspaceId="w" sessionId="s" onRegister={onRegister} />);
  const restoreHotTail = await screen.findByRole("checkbox", { name: "Override hot_tail_messages" }) as HTMLInputElement;
  const overriddenInput = screen.getByRole("textbox", { name: "Hot tail messages" }) as HTMLInputElement;
  expect(overriddenInput.value).toBe("4");

  fireEvent.click(restoreHotTail);
  expect(restoreHotTail.checked).toBe(false);
  expect(overriddenInput.value).toBe("8");
  expect(overriddenInput.disabled).toBe(false);
  fireEvent.click(screen.getByRole("button", { name: "Save changes" }));

  await waitFor(() => expect(saveSessionSettings).toHaveBeenLastCalledWith("s", {
    provider: "ollama",
    model: "example",
    agent: { max_steps: 5 },
  }));
});

it("displays skill discovery sources, validates non-empty selection, and saves a subset in workspace settings", async () => {
  render(<WorkspaceSettingsPanel workspacePath="/repo" workspaceId="w" onRegister={onRegister} />);
  const agents = await screen.findByRole("checkbox", { name: "Agents (.agents)" }) as HTMLInputElement;
  const claude = screen.getByRole("checkbox", { name: "Claude (.claude)" }) as HTMLInputElement;
  const codex = screen.getByRole("checkbox", { name: "Codex (.codex)" }) as HTMLInputElement;

  expect(agents.checked).toBe(true);
  expect(claude.checked).toBe(true);
  expect(codex.checked).toBe(true);
  expect(screen.getByText("Precedence: Workspace before User · Agents → Claude → Codex")).toBeTruthy();

  const saveButton = screen.getByRole("button", { name: "Save changes" }) as HTMLButtonElement;
  const resetButton = screen.getByRole("button", { name: "Reset" }) as HTMLButtonElement;
  expect(saveButton.disabled).toBe(true);

  fireEvent.click(agents);
  fireEvent.click(claude);
  fireEvent.click(codex);

  expect(screen.getByText("Select at least one skill source.")).toBeTruthy();
  expect(saveButton.disabled).toBe(true);
  expect(resetButton.disabled).toBe(false);

  fireEvent.click(resetButton);
  expect(agents.checked).toBe(true);
  expect(claude.checked).toBe(true);
  expect(codex.checked).toBe(true);
  expect(saveButton.disabled).toBe(true);

  fireEvent.click(claude);
  fireEvent.click(codex);
  expect(saveButton.disabled).toBe(false);
  fireEvent.click(saveButton);

  await waitFor(() => expect(saveWorkspaceSettings).toHaveBeenCalledWith("w", {
    agent: { max_steps: 20, max_run_seconds: 120 },
    disabled_tools: [],
    tool_approval: { mode: "never", tools: [] },
    compaction_threshold_ratio: 0.8,
    tail_preservation_ratio: 0.2,
    max_tool_output_chars: 12000,
    hot_tail_messages: 8,
    skill_sources: ["agents"],
  }));
});

it("allows editing and overriding skill_sources directly in session settings without clicking Inherited first", async () => {
  render(<WorkspaceSettingsPanel workspacePath="/repo" workspaceId="w" sessionId="s" onRegister={onRegister} />);
  const overrideSkillSources = await screen.findByRole("checkbox", { name: "Override skill_sources" }) as HTMLInputElement;
  const codex = screen.getByRole("checkbox", { name: "Codex (.codex)" }) as HTMLInputElement;
  expect(overrideSkillSources.checked).toBe(false);
  expect(codex.disabled).toBe(false);

  fireEvent.click(codex);
  expect(overrideSkillSources.checked).toBe(true);
  fireEvent.click(screen.getByRole("button", { name: "Save changes" }));

  await waitFor(() => expect(saveSessionSettings).toHaveBeenCalledWith("s", {
    provider: "ollama",
    model: "example",
    agent: { max_steps: 5 },
    skill_sources: ["agents", "claude"],
  }));

  cleanup();
  vi.mocked(getSessionSettings).mockResolvedValue({
    overrides: { provider: "ollama", model: "example", agent: { max_steps: 5 }, skill_sources: ["agents", "claude"] },
    effective: { ...defaults, agent: { ...defaults.agent, max_steps: 5 }, skill_sources: ["agents", "claude"] },
  });

  render(<WorkspaceSettingsPanel workspacePath="/repo" workspaceId="w" sessionId="s" onRegister={onRegister} />);
  const restoreSkillSources = await screen.findByRole("checkbox", { name: "Override skill_sources" }) as HTMLInputElement;
  const overriddenCodex = screen.getByRole("checkbox", { name: "Codex (.codex)" }) as HTMLInputElement;
  expect(overriddenCodex.checked).toBe(false);

  fireEvent.click(restoreSkillSources);
  expect(restoreSkillSources.checked).toBe(false);
  expect(overriddenCodex.checked).toBe(true);
  expect(overriddenCodex.disabled).toBe(false);
  fireEvent.click(screen.getByRole("button", { name: "Save changes" }));

  await waitFor(() => expect(saveSessionSettings).toHaveBeenLastCalledWith("s", {
    provider: "ollama",
    model: "example",
    agent: { max_steps: 5 },
  }));
});
