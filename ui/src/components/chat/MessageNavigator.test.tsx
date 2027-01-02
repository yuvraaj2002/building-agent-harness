// @vitest-environment jsdom
import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { MessageNavigator } from "./MessageNavigator";
import type { Message } from "../../types";

const makeMessage = (id: string, content: string, created_at: number): Message => ({
  id,
  role: "user",
  content,
  created_at,
});

describe("MessageNavigator", () => {
  it("shows message index out of total and formatted time in the preview card", () => {
    const messages = [
      makeMessage("m1", "First question", new Date(2026, 0, 1, 9, 5).getTime()),
      makeMessage("m2", "Second question", new Date(2026, 0, 1, 13, 13).getTime()),
      makeMessage("m3", "Third question", new Date(2026, 0, 1, 15, 45).getTime()),
    ];

    render(
      <MessageNavigator
        messages={messages}
        responses={{ m2: "Assistant reply preview" }}
        activeId="m3"
        onJump={vi.fn()}
      />,
    );

    const secondMarker = screen.getByRole("button", { name: "Jump to message 2" });
    fireEvent.focus(secondMarker);

    expect(screen.getByText("Second question")).toBeTruthy();
    expect(screen.getByText("Assistant reply preview")).toBeTruthy();
    expect(screen.getByText("2 of 3")).toBeTruthy();

    const expectedTime = new Intl.DateTimeFormat(undefined, {
      hour: "numeric",
      minute: "2-digit",
    }).format(messages[1].created_at);
    expect(screen.getByText(expectedTime)).toBeTruthy();
  });
});
