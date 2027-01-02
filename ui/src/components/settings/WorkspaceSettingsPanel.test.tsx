// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { WorkspaceSettingsPanel } from "./WorkspaceSettingsPanel";
import { getWorkspaceSettings, getSessionSettings, saveSessionSettings, saveWorkspaceSettings, listSkills, getSkillSearchStatus } from "../../api/client";

vi.mock("../../api/client", () => ({
  getWorkspaceSettings: vi.fn(), getSessionSettings: vi.fn(), saveSessionSettings: vi.fn(),
  registerWorkspace: vi.fn(), saveWorkspaceSettings: vi.fn(), listSkills: vi.fn(), getSkillSearchStatus: vi.fn(),
}));
const defaults = {
  agent: { max_steps: 20, max_run_seconds: 120 },
  disabled_tools: [],
  tool_approval: { mode: "never" as const, tools: [] },
  compaction_threshold_ratio: 0.8,
  tail_preservation_ratio: 0.2,
  disabled_skills: [],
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
  vi.mocked(listSkills).mockResolvedValue([]);
  vi.mocked(getSkillSearchStatus).mockResolvedValue({
    search_mode: "hybrid",
    model_id: "BAAI/bge-small-en-v1.5",
    fastembed_available: true,
    total_model_invocable: 0,
    indexed_count: 0,
    pending_count: 0,
    catalog_count: 0,
    omitted_count: 0,
  });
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
    disabled_skills: [],
    skill_search_mode: "hybrid",
    max_skill_description_chars: 160,
    max_skill_catalog_chars: 4000,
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
    disabled_skills: [],
    skill_search_mode: "hybrid",
    max_skill_description_chars: 160,
    max_skill_catalog_chars: 4000,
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
  expect(screen.getByText("Recent messages kept intact before older tool outputs are pruned.")).toBeTruthy();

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
    disabled_skills: [],
    skill_search_mode: "hybrid",
    max_skill_description_chars: 160,
    max_skill_catalog_chars: 4000,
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
    disabled_skills: [],
    skill_search_mode: "hybrid",
    max_skill_description_chars: 160,
    max_skill_catalog_chars: 4000,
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
    disabled_skills: [],
    skill_search_mode: "hybrid",
    max_skill_description_chars: 160,
    max_skill_catalog_chars: 4000,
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
    disabled_skills: [],
    skill_search_mode: "hybrid",
    max_skill_description_chars: 160,
    max_skill_catalog_chars: 4000,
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

it("displays individual skills, merges saved disabled_skills, and toggles/saves them in session settings", async () => {
  vi.mocked(getWorkspaceSettings).mockResolvedValue({
    ...defaults,
    disabled_skills: [{ name: "deploy", scope: "workspace", source: "agents" }],
  });
  vi.mocked(getSessionSettings).mockResolvedValue({
    overrides: { provider: "ollama", model: "example", agent: { max_steps: 5 } },
    effective: {
      ...defaults,
      agent: { ...defaults.agent, max_steps: 5 },
      disabled_skills: [{ name: "deploy", scope: "workspace", source: "agents" }],
    },
  });
  vi.mocked(listSkills).mockResolvedValue([
    { name: "deploy", description: "Deploy service.", scope: "workspace", source: "agents", disabled: true },
    { name: "lint", description: "Run linter.", scope: "user", source: "claude", disabled: false },
  ]);

  render(
    <WorkspaceSettingsPanel
      workspacePath="/repo"
      workspaceId="w"
      sessionId="s"
      section="skills"
      onRegister={onRegister}
    />,
  );

  const deployToggle = await screen.findByRole("switch", { name: "Enable skill deploy (workspace, agents)" }) as HTMLInputElement;
  const lintToggle = screen.getByRole("switch", { name: "Enable skill lint (user, claude)" }) as HTMLInputElement;
  const overrideDisabled = screen.getByRole("checkbox", { name: "Override disabled_skills" }) as HTMLInputElement;

  expect(listSkills).toHaveBeenCalledWith("s", expect.any(AbortSignal), { includeDisabled: true });
  expect(overrideDisabled.checked).toBe(false);
  expect(deployToggle.checked).toBe(false);
  expect(lintToggle.checked).toBe(true);
  expect(screen.getByText("1 disabled")).toBeTruthy();

  // Disable lint -> marks session override and saves canonical sorted list
  fireEvent.click(lintToggle);
  expect(overrideDisabled.checked).toBe(true);
  expect(screen.getByText("2 disabled")).toBeTruthy();

  fireEvent.click(screen.getByRole("button", { name: "Save changes" }));
  await waitFor(() => expect(saveSessionSettings).toHaveBeenCalledWith("s", {
    provider: "ollama",
    model: "example",
    agent: { max_steps: 5 },
    disabled_skills: [
      { name: "deploy", scope: "workspace", source: "agents" },
      { name: "lint", scope: "user", source: "claude" },
    ],
  }));

  // Unchecking override restores workspace defaults and removes disabled_skills from overrides
  fireEvent.click(overrideDisabled);
  expect(overrideDisabled.checked).toBe(false);
  expect(deployToggle.checked).toBe(false);
  expect(lintToggle.checked).toBe(true);

  fireEvent.click(screen.getByRole("button", { name: "Save changes" }));
  await waitFor(() => expect(saveSessionSettings).toHaveBeenLastCalledWith("s", {
    provider: "ollama",
    model: "example",
    agent: { max_steps: 5 },
  }));
});

it("allows re-enabling a saved disabled skill in workspace mode even without a session catalog", async () => {
  vi.mocked(getWorkspaceSettings).mockResolvedValue({
    ...defaults,
    disabled_skills: [{ name: "legacy", scope: "user", source: "codex" }],
  });

  render(
    <WorkspaceSettingsPanel
      workspacePath="/repo"
      workspaceId="w"
      section="skills"
      onRegister={onRegister}
    />,
  );

  const legacyToggle = await screen.findByRole("switch", { name: "Enable skill legacy (user, codex)" }) as HTMLInputElement;
  expect(legacyToggle.checked).toBe(false);
  expect(screen.getByText("1 disabled")).toBeTruthy();

  fireEvent.click(legacyToggle);
  expect(legacyToggle.checked).toBe(true);
  expect(screen.getByText("All enabled")).toBeTruthy();

  fireEvent.click(screen.getByRole("button", { name: "Save changes" }));
  await waitFor(() => expect(saveWorkspaceSettings).toHaveBeenCalledWith("w", {
    agent: { max_steps: 20, max_run_seconds: 120 },
    disabled_tools: [],
    tool_approval: { mode: "never", tools: [] },
    compaction_threshold_ratio: 0.8,
    tail_preservation_ratio: 0.2,
    max_tool_output_chars: 12000,
    hot_tail_messages: 8,
    skill_sources: ["agents", "claude", "codex"],
    disabled_skills: [],
    skill_search_mode: "hybrid",
    max_skill_description_chars: 160,
    max_skill_catalog_chars: 4000,
  }));
});

it("shows an inline error when loading the skill catalog fails", async () => {
  vi.mocked(listSkills).mockRejectedValue(new Error("Skill catalog unavailable"));

  render(
    <WorkspaceSettingsPanel
      workspacePath="/repo"
      workspaceId="w"
      sessionId="s"
      section="skills"
      onRegister={onRegister}
    />,
  );

  expect(await screen.findByText("Could not load skills: Skill catalog unavailable")).toBeTruthy();
});

it("shows shadow badges for colliding skills and refreshes catalog after saving", async () => {
  vi.mocked(listSkills)
    .mockResolvedValueOnce([
      {
        name: "deploy",
        description: "Workspace deploy.",
        scope: "workspace",
        source: "agents",
        disabled: false,
        shadows: [{ scope: "user", source: "agents" }],
      },
      {
        name: "review",
        description: "Workspace review.",
        scope: "workspace",
        source: "agents",
        disabled: false,
        shadows: [
          { scope: "workspace", source: "claude" },
          { scope: "user", source: "agents" },
        ],
      },
      {
        name: "lint",
        description: "Lint.",
        scope: "workspace",
        source: "agents",
        disabled: false,
        shadows: [],
      },
    ])
    .mockResolvedValueOnce([
      {
        name: "deploy",
        description: "Workspace deploy.",
        scope: "workspace",
        source: "agents",
        disabled: true,
        shadows: [],
      },
      {
        name: "deploy",
        description: "User deploy.",
        scope: "user",
        source: "agents",
        disabled: false,
        shadows: [],
      },
    ]);

  render(
    <WorkspaceSettingsPanel
      workspacePath="/repo"
      workspaceId="w"
      sessionId="s"
      section="skills"
      onRegister={onRegister}
    />,
  );

  expect(await screen.findByText("Overrides user/agents")).toBeTruthy();
  const multiBadge = screen.getByText("Shadows 2");
  expect(multiBadge.getAttribute("title")).toBe("Overrides workspace/claude, user/agents");

  // Disable workspace deploy and save -> badge clears and catalog refreshes with promoted user copy
  const deployToggle = screen.getByRole("switch", { name: "Enable skill deploy (workspace, agents)" });
  fireEvent.click(deployToggle);
  expect(screen.queryByText("Overrides user/agents")).toBeNull();

  fireEvent.click(screen.getByRole("button", { name: "Save changes" }));
  await waitFor(() => {
    expect(screen.getByRole("switch", { name: "Enable skill deploy (user, agents)" })).toBeTruthy();
  });
  expect(screen.queryByText("Overrides user/agents")).toBeNull();
});

it("displays, validates, resets, and saves skill catalog budget settings in workspace settings", async () => {
  render(<WorkspaceSettingsPanel workspacePath="/repo" workspaceId="w" initialSection="skills" onRegister={onRegister} />);
  const descLimit = await screen.findByRole("textbox", { name: "Skill description limit" }) as HTMLInputElement;
  const catalogBudget = screen.getByRole("textbox", { name: "Skill catalog budget" }) as HTMLInputElement;
  expect(descLimit.value).toBe("160");
  expect(catalogBudget.value).toBe("4000");

  const saveButton = screen.getByRole("button", { name: "Save changes" }) as HTMLButtonElement;
  const resetButton = screen.getByRole("button", { name: "Reset" }) as HTMLButtonElement;
  expect(saveButton.disabled).toBe(true);

  fireEvent.change(descLimit, { target: { value: "20" } });
  expect(descLimit.getAttribute("aria-invalid")).toBe("true");
  expect(saveButton.disabled).toBe(true);
  expect(resetButton.disabled).toBe(false);

  fireEvent.click(resetButton);
  expect(descLimit.value).toBe("160");
  expect(saveButton.disabled).toBe(true);

  fireEvent.change(descLimit, { target: { value: "100" } });
  fireEvent.change(catalogBudget, { target: { value: "2500" } });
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
    skill_sources: ["agents", "claude", "codex"],
    disabled_skills: [],
    skill_search_mode: "hybrid",
    max_skill_description_chars: 100,
    max_skill_catalog_chars: 2500,
  }));
});

it("allows overriding skill catalog budget settings in session settings", async () => {
  render(<WorkspaceSettingsPanel workspacePath="/repo" workspaceId="w" sessionId="s" initialSection="skills" onRegister={onRegister} />);
  const overrideDesc = await screen.findByRole("checkbox", { name: "Override max_skill_description_chars" }) as HTMLInputElement;
  const overrideCatalog = screen.getByRole("checkbox", { name: "Override max_skill_catalog_chars" }) as HTMLInputElement;
  const descLimit = screen.getByRole("textbox", { name: "Skill description limit" }) as HTMLInputElement;
  const catalogBudget = screen.getByRole("textbox", { name: "Skill catalog budget" }) as HTMLInputElement;
  expect(overrideDesc.checked).toBe(false);
  expect(overrideCatalog.checked).toBe(false);

  fireEvent.change(descLimit, { target: { value: "120" } });
  fireEvent.change(catalogBudget, { target: { value: "1500" } });
  expect(overrideDesc.checked).toBe(true);
  expect(overrideCatalog.checked).toBe(true);

  fireEvent.click(screen.getByRole("button", { name: "Save changes" }));
  await waitFor(() => expect(saveSessionSettings).toHaveBeenCalledWith("s", {
    provider: "ollama",
    model: "example",
    agent: { max_steps: 5 },
    max_skill_description_chars: 120,
    max_skill_catalog_chars: 1500,
  }));
});

it("shows warning badge and exclusion notice for oversized/invalid skills", async () => {
  vi.mocked(listSkills).mockResolvedValue([
    { name: "lint", description: "Run linter.", scope: "workspace", source: "agents", disabled: false },
    {
      name: "huge-skill",
      description: "",
      scope: "workspace",
      source: "agents",
      disabled: false,
      invalid: true,
      oversized: true,
      reason: "skill file exceeds 50000 bytes (60000 bytes)",
      size_bytes: 60000,
      max_bytes: 50000,
    },
  ]);

  render(
    <WorkspaceSettingsPanel
      workspacePath="/repo"
      workspaceId="w"
      sessionId="s"
      section="skills"
      onRegister={onRegister}
    />,
  );

  expect(await screen.findByText("Oversized (60,000 / 50,000 B)")).toBeTruthy();
  expect(
    screen.getByText("Excluded from agent catalog — 60,000 bytes exceeds 50,000 byte limit."),
  ).toBeTruthy();
  const hugeToggle = screen.getByRole("switch", {
    name: "Enable skill huge-skill (workspace, agents)",
  }) as HTMLInputElement;
  expect(hugeToggle.checked).toBe(false);
  expect(hugeToggle.disabled).toBe(true);
});

it("displays and updates trust_workspace_skills in workspace settings", async () => {
  vi.mocked(getWorkspaceSettings).mockResolvedValue({
    ...defaults,
    trust_workspace_skills: null,
  });

  render(
    <WorkspaceSettingsPanel
      workspacePath="/repo"
      workspaceId="w"
      section="skills"
      onRegister={onRegister}
    />,
  );

  expect(await screen.findByText("Undecided")).toBeTruthy();
  const trustButton = screen.getByRole("button", { name: "Trust workspace skills" });
  const disableButton = screen.getByRole("button", { name: "Keep disabled" });
  expect(trustButton.getAttribute("aria-pressed")).toBe("false");
  expect(disableButton.getAttribute("aria-pressed")).toBe("false");

  fireEvent.click(trustButton);
  expect(trustButton.getAttribute("aria-pressed")).toBe("true");
  expect(screen.getByText("Trusted")).toBeTruthy();

  fireEvent.click(screen.getByRole("button", { name: "Save changes" }));
  await waitFor(() => expect(saveWorkspaceSettings).toHaveBeenCalledWith("w", expect.objectContaining({
    trust_workspace_skills: true,
  })));
});

it("shows workspace skill trust as read-only in session settings", async () => {
  vi.mocked(getSessionSettings).mockResolvedValue({
    overrides: { provider: "ollama", model: "example" },
    effective: { ...defaults, trust_workspace_skills: false },
  });

  render(
    <WorkspaceSettingsPanel
      workspacePath="/repo"
      workspaceId="w"
      sessionId="s"
      section="skills"
      onRegister={onRegister}
    />,
  );

  expect(await screen.findByText("Disabled")).toBeTruthy();
  expect(screen.getByText("Managed at the workspace level.")).toBeTruthy();
  expect(screen.queryByRole("button", { name: "Trust workspace skills" })).toBeNull();
});

it("displays and saves skill_search_mode in workspace and session settings", async () => {
  render(<WorkspaceSettingsPanel workspacePath="/repo" workspaceId="w" initialSection="skills" onRegister={onRegister} />);
  const hybridBtn = await screen.findByRole("button", { name: "Hybrid (RRF)" });
  const keywordBtn = screen.getByRole("button", { name: "Keyword Only" });
  expect(hybridBtn.getAttribute("aria-pressed")).toBe("true");
  expect(keywordBtn.getAttribute("aria-pressed")).toBe("false");

  fireEvent.click(keywordBtn);
  expect(keywordBtn.getAttribute("aria-pressed")).toBe("true");

  fireEvent.click(screen.getByRole("button", { name: "Save changes" }));
  await waitFor(() => expect(saveWorkspaceSettings).toHaveBeenCalledWith("w", expect.objectContaining({
    skill_search_mode: "keyword",
  })));
});

it("allows overriding and restoring skill_search_mode in session settings", async () => {
  render(<WorkspaceSettingsPanel workspacePath="/repo" workspaceId="w" sessionId="s" initialSection="skills" onRegister={onRegister} />);
  const overrideCheckbox = await screen.findByRole("checkbox", { name: "Override skill_search_mode" }) as HTMLInputElement;
  const hybridBtn = screen.getByRole("button", { name: "Hybrid (RRF)" });
  const keywordBtn = screen.getByRole("button", { name: "Keyword Only" });
  expect(overrideCheckbox.checked).toBe(false);
  expect(hybridBtn.getAttribute("aria-pressed")).toBe("true");

  fireEvent.click(keywordBtn);
  expect(overrideCheckbox.checked).toBe(true);
  expect(keywordBtn.getAttribute("aria-pressed")).toBe("true");

  fireEvent.click(screen.getByRole("button", { name: "Save changes" }));
  await waitFor(() => expect(saveSessionSettings).toHaveBeenCalledWith("s", {
    provider: "ollama",
    model: "example",
    agent: { max_steps: 5 },
    skill_search_mode: "keyword",
  }));

  fireEvent.click(overrideCheckbox);
  expect(overrideCheckbox.checked).toBe(false);
  expect(hybridBtn.getAttribute("aria-pressed")).toBe("true");
});

it("renders embedding index status pills and catalog overflow notice when sessionId is present", async () => {
  vi.mocked(getSkillSearchStatus).mockResolvedValueOnce({
    search_mode: "hybrid",
    model_id: "BAAI/bge-small-en-v1.5",
    fastembed_available: true,
    total_model_invocable: 12,
    indexed_count: 12,
    pending_count: 0,
    catalog_count: 9,
    omitted_count: 3,
  });

  const { rerender } = render(
    <WorkspaceSettingsPanel workspacePath="/repo" workspaceId="w" sessionId="s" initialSection="skills" onRegister={onRegister} />,
  );

  expect(await screen.findByText("Ready · 12/12 indexed (BAAI/bge-small-en-v1.5)")).toBeTruthy();
  expect(screen.getByText(/3 skills exceed the Level-1 catalog budget/i)).toBeTruthy();

  vi.mocked(getSkillSearchStatus).mockResolvedValueOnce({
    search_mode: "hybrid",
    model_id: "BAAI/bge-small-en-v1.5",
    fastembed_available: true,
    total_model_invocable: 12,
    indexed_count: 4,
    pending_count: 8,
    catalog_count: 12,
    omitted_count: 0,
  });

  rerender(
    <WorkspaceSettingsPanel workspacePath="/repo" workspaceId="w" sessionId="s-2" initialSection="skills" onRegister={onRegister} />,
  );
  expect(await screen.findByText("Indexing in background (4/12)...")).toBeTruthy();

  vi.mocked(getSkillSearchStatus).mockResolvedValueOnce({
    search_mode: "keyword",
    model_id: "BAAI/bge-small-en-v1.5",
    fastembed_available: false,
    total_model_invocable: 5,
    indexed_count: 0,
    pending_count: 0,
    catalog_count: 5,
    omitted_count: 0,
  });

  rerender(
    <WorkspaceSettingsPanel workspacePath="/repo" workspaceId="w" sessionId="s-3" initialSection="skills" onRegister={onRegister} />,
  );
  expect(await screen.findByText("Keyword fallback active (fastembed not installed)")).toBeTruthy();
});
