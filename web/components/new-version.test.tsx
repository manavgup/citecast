import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, expect, test, vi } from "vitest";

import { NewVersionOffer } from "./new-version";

afterEach(cleanup);

test("the offer says questions do not move across [T-PLY-19] [PLY-021] [M6.18]", async () => {
  const user = userEvent.setup();
  const keep = vi.fn();
  render(<NewVersionOffer version="version-2" onKeep={keep} />);

  expect(screen.getByText(/questions do not move across/i)).toBeDefined();
  const open = screen.getByRole("link", { name: /open the new version/i });
  expect(open.getAttribute("href")).toBe("/listen/version-2");

  await user.click(screen.getByRole("button", { name: /keep this copy/i }));
  expect(keep).toHaveBeenCalledOnce();
});
