// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { WorkspaceSkillsTrustDialog } from "./WorkspaceSkillsTrustDialog";
import type { WorkspaceTrustSkill } from "../../api/types";

afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

const skills: WorkspaceTrustSkill[] = [
  {
    name: "deploy-helper",
    description: "Helps deploy the service.",
    source: "agents",
    overrides_user_skill: false,
  },
  {
    name: "explain-concept",
    description: "Overrides user explanation style.",
    source: "claude",
    overrides_user_skill: true,
  },
];

describe("WorkspaceSkillsTrustDialog", () => {
  it("lists discovered workspace skills and highlights personal skill overrides", () => {
    render(
      <WorkspaceSkillsTrustDialog
        workspacePath="/repos/my-app"
        skills={skills}
        onDecision={vi.fn()}
        onClose={vi.fn()}
      />,
    );

    expect(
      screen.getByRole("heading", { name: "Do you trust workspace skills in this repository?" }),
    ).toBeTruthy();
    expect(screen.getByText("my-app")).toBeTruthy();
    expect(screen.getByText("deploy-helper")).toBeTruthy();
    expect(screen.getByText(".agents")).toBeTruthy();
    expect(screen.getByText("explain-concept")).toBeTruthy();
    expect(screen.getByText(".claude")).toBeTruthy();
    expect(screen.getByText("Overrides your personal skill")).toBeTruthy();
    expect(
      screen.getByText(/share a name with your personal skills and will override them if trusted/i),
    ).toBeTruthy();
  });

  it("omits the override warning when no skill overrides a user skill", () => {
    render(
      <WorkspaceSkillsTrustDialog
        workspacePath="/repos/clean-app"
        skills={[skills[0]]}
        onDecision={vi.fn()}
        onClose={vi.fn()}
      />,
    );

    expect(screen.queryByText("Overrides your personal skill")).toBeNull();
    expect(
      screen.queryByText(/share a name with your personal skills/i),
    ).toBeNull();
  });

  it("submits trust=true and trust=false decisions", async () => {
    const onDecision = vi.fn().mockResolvedValue(undefined);
    render(
      <WorkspaceSkillsTrustDialog
        workspacePath="/repos/my-app"
        skills={skills}
        onDecision={onDecision}
        onClose={vi.fn()}
      />,
    );

    fireEvent.click(screen.getByRole("button", { name: "Trust Workspace Skills" }));
    await waitFor(() => expect(onDecision).toHaveBeenCalledWith(true));

    cleanup();
    const onDecisionFalse = vi.fn().mockResolvedValue(undefined);
    render(
      <WorkspaceSkillsTrustDialog
        workspacePath="/repos/my-app"
        skills={skills}
        onDecision={onDecisionFalse}
        onClose={vi.fn()}
      />,
    );

    fireEvent.click(screen.getByRole("button", { name: "Keep Disabled" }));
    await waitFor(() => expect(onDecisionFalse).toHaveBeenCalledWith(false));
  });

  it("displays an error and re-enables buttons if saving fails", async () => {
    const onDecision = vi.fn().mockRejectedValue(new Error("Network failure"));
    render(
      <WorkspaceSkillsTrustDialog
        workspacePath="/repos/my-app"
        skills={skills}
        onDecision={onDecision}
        onClose={vi.fn()}
      />,
    );

    fireEvent.click(screen.getByRole("button", { name: "Trust Workspace Skills" }));
    const alert = await screen.findByRole("alert");
    expect(alert.textContent).toContain("Network failure");
    expect(
      (screen.getByRole("button", { name: "Trust Workspace Skills" }) as HTMLButtonElement).disabled,
    ).toBe(false);
    expect(
      (screen.getByRole("button", { name: "Keep Disabled" }) as HTMLButtonElement).disabled,
    ).toBe(false);
  });
});
