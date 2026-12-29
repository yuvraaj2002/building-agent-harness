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
  fireEvent.click(await screen.findByRole("tab", { name: "Context & Compaction" }));
  const threshold = screen.getByRole("spinbutton", { name: "Compaction threshold ratio" }) as HTMLInputElement;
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
  fireEvent.click(await screen.findByRole("tab", { name: "Context & Compaction" }));
  const overrideThreshold = screen.getByRole("checkbox", { name: "Override compaction_threshold_ratio" }) as HTMLInputElement;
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
  render(<WorkspaceSettingsPanel workspacePath="/repo" workspaceId="w" initialSection="context" onRegister={onRegister} />);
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
  render(<WorkspaceSettingsPanel workspacePath="/repo" workspaceId="w" sessionId="s" initialSection="context" onRegister={onRegister} />);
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
  render(<WorkspaceSettingsPanel workspacePath="/repo" workspaceId="w" initialSection="context" onRegister={onRegister} />);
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
  render(<WorkspaceSettingsPanel workspacePath="/repo" workspaceId="w" sessionId="s" initialSection="context" onRegister={onRegister} />);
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

  render(<WorkspaceSettingsPanel workspacePath="/repo" workspaceId="w" sessionId="s" initialSection="context" onRegister={onRegister} />);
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

it("navigates between sections via tabs and supports initialSection", async () => {
  render(<WorkspaceSettingsPanel workspacePath="/repo" workspaceId="w" onRegister={onRegister} />);
  const limitsTab = await screen.findByRole("tab", { name: "Run Limits" });
  const contextTab = screen.getByRole("tab", { name: "Context & Compaction" });
  const toolsTab = screen.getByRole("tab", { name: "Tools & Approvals" });
  const skillsTab = screen.getByRole("tab", { name: "Skills" });

  expect(limitsTab.getAttribute("aria-selected")).toBe("true");
  expect(screen.getByRole("textbox", { name: "Maximum steps" })).toBeTruthy();
  expect(screen.queryByRole("spinbutton", { name: "Compaction threshold ratio" })).toBeNull();

  fireEvent.click(contextTab);
  expect(contextTab.getAttribute("aria-selected")).toBe("true");
  expect(screen.getByRole("spinbutton", { name: "Compaction threshold ratio" })).toBeTruthy();
  expect(screen.queryByRole("textbox", { name: "Maximum steps" })).toBeNull();

  fireEvent.click(toolsTab);
  expect(toolsTab.getAttribute("aria-selected")).toBe("true");
  expect(screen.getByRole("searchbox", { name: "Filter tools" })).toBeTruthy();
  expect(screen.getByRole("radio", { name: /Always ask/ })).toBeTruthy();

  fireEvent.click(skillsTab);
  expect(skillsTab.getAttribute("aria-selected")).toBe("true");
  expect(screen.getByRole("checkbox", { name: "Agents (.agents)" })).toBeTruthy();

  cleanup();
  render(<WorkspaceSettingsPanel workspacePath="/repo" workspaceId="w" initialSection="tools" onRegister={onRegister} />);
  const initialToolsTab = await screen.findByRole("tab", { name: "Tools & Approvals" });
  expect(initialToolsTab.getAttribute("aria-selected")).toBe("true");
  expect(screen.getByRole("searchbox", { name: "Filter tools" })).toBeTruthy();
});

it("preserves unsaved edits across section switches and saves them together", async () => {
  render(<WorkspaceSettingsPanel workspacePath="/repo" workspaceId="w" onRegister={onRegister} />);
  const steps = await screen.findByRole("textbox", { name: "Maximum steps" }) as HTMLInputElement;
  fireEvent.change(steps, { target: { value: "35" } });

  fireEvent.click(screen.getByRole("tab", { name: "Context & Compaction" }));
  const threshold = screen.getByRole("spinbutton", { name: "Compaction threshold ratio" }) as HTMLInputElement;
  fireEvent.change(threshold, { target: { value: "0.7" } });

  fireEvent.click(screen.getByRole("tab", { name: "Tools & Approvals" }));
  fireEvent.click(screen.getByRole("radio", { name: /Always ask/ }));

  fireEvent.click(screen.getByRole("tab", { name: "Skills" }));
  fireEvent.click(screen.getByRole("checkbox", { name: "Codex (.codex)" }));

  fireEvent.click(screen.getByRole("tab", { name: "Run Limits" }));
  expect((screen.getByRole("textbox", { name: "Maximum steps" }) as HTMLInputElement).value).toBe("35");

  fireEvent.click(screen.getByRole("button", { name: "Save changes" }));
  await waitFor(() => expect(saveWorkspaceSettings).toHaveBeenCalledWith("w", {
    agent: { max_steps: 35, max_run_seconds: 120 },
    disabled_tools: [],
    tool_approval: { mode: "always", tools: [] },
    compaction_threshold_ratio: 0.7,
    tail_preservation_ratio: 0.2,
    max_tool_output_chars: 12000,
    hot_tail_messages: 8,
    skill_sources: ["agents", "claude"],
  }));
});

it("displays skill discovery sources, validates non-empty selection, and saves a subset in workspace settings", async () => {
  render(<WorkspaceSettingsPanel workspacePath="/repo" workspaceId="w" onRegister={onRegister} />);
  fireEvent.click(await screen.findByRole("tab", { name: "Skills" }));
  const agents = screen.getByRole("checkbox", { name: "Agents (.agents)" }) as HTMLInputElement;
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
  render(<WorkspaceSettingsPanel workspacePath="/repo" workspaceId="w" sessionId="s" initialSection="skills" onRegister={onRegister} />);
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

  render(<WorkspaceSettingsPanel workspacePath="/repo" workspaceId="w" sessionId="s" initialSection="skills" onRegister={onRegister} />);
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

it("navigates between sections via tabs and supports initialSection", async () => {
  render(<WorkspaceSettingsPanel workspacePath="/repo" workspaceId="w" onRegister={onRegister} />);
  const limitsTab = await screen.findByRole("tab", { name: "Run Limits" });
  const contextTab = screen.getByRole("tab", { name: "Context & Compaction" });
  const toolsTab = screen.getByRole("tab", { name: "Tools & Approvals" });
  const skillsTab = screen.getByRole("tab", { name: "Skills" });

  expect(limitsTab.getAttribute("aria-selected")).toBe("true");
  expect(screen.getByRole("textbox", { name: "Maximum steps" })).toBeTruthy();
  expect(screen.queryByRole("spinbutton", { name: "Compaction threshold ratio" })).toBeNull();

  fireEvent.click(contextTab);
  expect(contextTab.getAttribute("aria-selected")).toBe("true");
  expect(screen.getByRole("spinbutton", { name: "Compaction threshold ratio" })).toBeTruthy();
  expect(screen.queryByRole("textbox", { name: "Maximum steps" })).toBeNull();

  fireEvent.click(toolsTab);
  expect(toolsTab.getAttribute("aria-selected")).toBe("true");
  expect(screen.getByRole("searchbox", { name: "Filter tools" })).toBeTruthy();
  expect(screen.getByRole("radio", { name: /Always ask/ })).toBeTruthy();

  fireEvent.click(skillsTab);
  expect(skillsTab.getAttribute("aria-selected")).toBe("true");
  expect(screen.getByRole("checkbox", { name: "Agents (.agents)" })).toBeTruthy();

  cleanup();
  render(<WorkspaceSettingsPanel workspacePath="/repo" workspaceId="w" initialSection="tools" onRegister={onRegister} />);
  const initialToolsTab = await screen.findByRole("tab", { name: "Tools & Approvals" });
  expect(initialToolsTab.getAttribute("aria-selected")).toBe("true");
  expect(screen.getByRole("searchbox", { name: "Filter tools" })).toBeTruthy();
});

it("preserves unsaved edits across section switches and saves them together", async () => {
  render(<WorkspaceSettingsPanel workspacePath="/repo" workspaceId="w" onRegister={onRegister} />);
  const steps = await screen.findByRole("textbox", { name: "Maximum steps" }) as HTMLInputElement;
  fireEvent.change(steps, { target: { value: "35" } });

  fireEvent.click(screen.getByRole("tab", { name: "Context & Compaction" }));
  const threshold = screen.getByRole("spinbutton", { name: "Compaction threshold ratio" }) as HTMLInputElement;
  fireEvent.change(threshold, { target: { value: "0.7" } });

  fireEvent.click(screen.getByRole("tab", { name: "Tools & Approvals" }));
  fireEvent.click(screen.getByRole("radio", { name: /Always ask/ }));

  fireEvent.click(screen.getByRole("tab", { name: "Skills" }));
  fireEvent.click(screen.getByRole("checkbox", { name: "Codex (.codex)" }));

  fireEvent.click(screen.getByRole("tab", { name: "Run Limits" }));
  expect((screen.getByRole("textbox", { name: "Maximum steps" }) as HTMLInputElement).value).toBe("35");

  fireEvent.click(screen.getByRole("button", { name: "Save changes" }));
  await waitFor(() => expect(saveWorkspaceSettings).toHaveBeenCalledWith("w", {
    agent: { max_steps: 35, max_run_seconds: 120 },
    disabled_tools: [],
    tool_approval: { mode: "always", tools: [] },
    compaction_threshold_ratio: 0.7,
    tail_preservation_ratio: 0.2,
    max_tool_output_chars: 12000,
    hot_tail_messages: 8,
    skill_sources: ["agents", "claude"],
  }));
});


it("renders only the requested section without tabs when section prop is provided", async () => {
  render(
    <WorkspaceSettingsPanel
      workspacePath="/repo"
      workspaceId="w"
      sessionId="s"
      section="skills"
      onRegister={onRegister}
    />,
  );

  const codex = await screen.findByRole("checkbox", { name: "Codex (.codex)" }) as HTMLInputElement;
  expect(codex.checked).toBe(true);
  expect(screen.queryByRole("tablist")).toBeNull();
  expect(screen.queryAllByRole("tab")).toHaveLength(0);
  expect(screen.queryByRole("textbox", { name: "Maximum steps" })).toBeNull();
  expect(screen.getByText(/Session settings override workspace defaults\./)).toBeTruthy();

  fireEvent.click(codex);
  fireEvent.click(screen.getByRole("button", { name: "Save changes" }));

  await waitFor(() => expect(saveSessionSettings).toHaveBeenCalledWith("s", {
    provider: "ollama",
    model: "example",
    agent: { max_steps: 5 },
    skill_sources: ["agents", "claude"],
  }));

  cleanup();
  render(
    <WorkspaceSettingsPanel
      workspacePath="/repo"
      workspaceId="w"
      section="context"
      onRegister={onRegister}
    />,
  );

  expect(await screen.findByRole("spinbutton", { name: "Compaction threshold ratio" })).toBeTruthy();
  expect(screen.queryByRole("tablist")).toBeNull();
  expect(screen.queryByRole("checkbox", { name: "Agents (.agents)" })).toBeNull();
});
