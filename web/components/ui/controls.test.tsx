import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, test, vi } from "vitest";

import { Alert } from "./alert";
import { Button, ButtonLink } from "./button";
import { Card } from "./card";
import { Field } from "./field";
import { IconButton } from "./icon-button";
import { Tag } from "./tag";

afterEach(cleanup);

describe("shared controls by keyboard [PLY-001] [M6.1]", () => {
  test("Tab reaches each control, and Enter or Space uses it", async () => {
    const user = userEvent.setup();
    const play = vi.fn();
    const ask = vi.fn();
    render(
      <Card>
        <Field label="Your question" name="question" />
        <Button onClick={play}>Play</Button>
        <Button variant="primary" onClick={ask}>
          Ask
        </Button>
        <Button variant="plain">Sign out</Button>
        <IconButton label="Pause" onClick={play}>
          ||
        </IconButton>
        <ButtonLink href="/listen/one">Resume Sample</ButtonLink>
      </Card>,
    );

    await user.tab();
    expect(document.activeElement).toBe(screen.getByLabelText("Your question"));
    await user.keyboard("Why?");
    expect(screen.getByLabelText("Your question")).toHaveProperty(
      "value",
      "Why?",
    );

    await user.tab();
    expect(document.activeElement).toBe(
      screen.getByRole("button", { name: "Play" }),
    );
    await user.keyboard("{Enter}");
    expect(play).toHaveBeenCalledTimes(1);

    await user.tab();
    expect(document.activeElement).toBe(
      screen.getByRole("button", { name: "Ask" }),
    );
    await user.keyboard(" ");
    expect(ask).toHaveBeenCalledTimes(1);

    await user.tab();
    expect(document.activeElement).toBe(
      screen.getByRole("button", { name: "Sign out" }),
    );

    await user.tab();
    expect(document.activeElement).toBe(
      screen.getByRole("button", { name: "Pause" }),
    );
    await user.keyboard("{Enter}");
    expect(play).toHaveBeenCalledTimes(2);

    await user.tab();
    expect(document.activeElement).toBe(
      screen.getByRole("link", { name: "Resume Sample" }),
    );
  });

  test("a disabled button is skipped, and colour is not the only signal", async () => {
    const user = userEvent.setup();
    const send = vi.fn();
    render(
      <>
        <Button variant="primary" disabled onClick={send}>
          Ask
        </Button>
        <Tag tone="amber">Not covered</Tag>
        <Alert>That name or password is not right.</Alert>
      </>,
    );
    expect(screen.getByRole("button", { name: "Ask" })).toHaveProperty(
      "disabled",
      true,
    );
    await user.tab();
    expect(document.activeElement).not.toBe(
      screen.getByRole("button", { name: "Ask" }),
    );
    expect(send).not.toHaveBeenCalled();
    expect(screen.getByText("Not covered")).toBeDefined();
    expect(screen.getByRole("alert").textContent).toBe(
      "That name or password is not right.",
    );
  });

  test("every shared control is named for a screen reader", () => {
    render(
      <>
        <Field label="Name" name="name" />
        <Button>Try again</Button>
        <IconButton label="Play">▶</IconButton>
        <ButtonLink href="/">Back to episodes</ButtonLink>
      </>,
    );
    expect(screen.getByLabelText("Name")).toBeDefined();
    expect(screen.getByRole("button", { name: "Try again" })).toBeDefined();
    expect(screen.getByRole("button", { name: "Play" })).toBeDefined();
    expect(
      screen.getByRole("link", { name: "Back to episodes" }),
    ).toBeDefined();
  });
});
