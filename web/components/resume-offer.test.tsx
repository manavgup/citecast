import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, expect, test, vi } from "vitest";

import { ResumeOffer } from "./resume-offer";

afterEach(cleanup);

test("the player offers to resume at the last saved word [PLY-006] [M6.2]", async () => {
  const user = userEvent.setup();
  const resume = vi.fn();
  const startOver = vi.fn();
  render(<ResumeOffer onResume={resume} onStartOver={startOver} />);

  expect(
    screen.getByText(
      "Resume at the last saved word? It is at most 10 seconds behind where you were.",
    ),
  ).toBeDefined();

  await user.tab();
  expect(document.activeElement).toBe(
    screen.getByRole("button", { name: "Resume" }),
  );
  await user.keyboard("{Enter}");
  expect(resume).toHaveBeenCalledTimes(1);

  await user.tab();
  expect(document.activeElement).toBe(
    screen.getByRole("button", { name: "Start from the beginning" }),
  );
  await user.keyboard(" ");
  expect(startOver).toHaveBeenCalledTimes(1);
});
