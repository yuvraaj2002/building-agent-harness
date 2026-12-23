// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { WorkspaceSettingsPanel } from "./WorkspaceSettingsPanel";
import { getWorkspaceSettings, getSessionSettings, saveSessionSettings } from "../api/client";

vi.mock("../api/client", () => ({
  getWorkspaceSettings: vi.fn(), getSessionSettings: vi.fn(), saveSessionSettings: vi.fn(),
  registerWorkspace: vi.fn(), saveWorkspaceSettings: vi.fn(),
}));
const defaults = { agent: { max_steps: 20, max_run_seconds: 120 }, disabled_tools: [], tool_approval: { mode: "never" as const, tools: [] } };
const onRegister = vi.fn();
beforeEach(() => {
  vi.mocked(getWorkspaceSettings).mockResolvedValue(defaults);
  vi.mocked(getSessionSettings).mockResolvedValue({
    overrides: { provider: "ollama", model: "example", agent: { max_steps: 5 } },
    effective: { ...defaults, agent: { ...defaults.agent, max_steps: 5 } },
  });
  vi.mocked(saveSessionSettings).mockImplementation(async (_id, value) => value);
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
