import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";

import Home from "./page";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

/** Answers each call by its method and path, as the API would. */
function server(answers: Record<string, () => [number, unknown]>) {
  const fetch = vi.fn((path: string, { method }: { method: string }) => {
    const [status, body] = answers[`${method} ${path}`]?.() ?? [404, {}];
    return Promise.resolve({
      ok: status < 300,
      status,
      json: () => Promise.resolve(body),
    });
  });
  vi.stubGlobal("fetch", fetch);
  return fetch;
}

const episode = {
  id: "one",
  title: "Sample",
  about: "",
  chapters: 3,
  duration_ms: 251_000,
  percent: 40,
};

test("someone who is not signed in sees the form, then their episodes [M6.2]", async () => {
  let signedIn = false;
  server({
    "GET /api/me": () => (signedIn ? [200, { name: "ana" }] : [401, {}]),
    "POST /api/sessions": () => {
      signedIn = true;
      return [204, null];
    },
    "GET /api/episodes": () => [200, { episodes: [episode] }],
  });
  render(<Home />);
  await screen.findByRole("heading", { name: "Sign in to Citecast" });
  const fill = (label: string, value: string) =>
    fireEvent.change(screen.getByLabelText(label), { target: { value } });
  fill("Name", "ana");
  fill("Password", "secret");
  fireEvent.click(screen.getByRole("button", { name: "Sign in" }));
  const link = await screen.findByRole("link", { name: "Resume Sample" });
  expect(link.getAttribute("href")).toBe("/listen/one");
  expect(screen.getByText("3 chapters · 4 min")).toBeDefined();
  expect(screen.getByText("AI-generated")).toBeDefined();
});

test("a wrong password is explained, and the form stays [M6.2]", async () => {
  const wrong = { detail: { code: "wrong_name_or_password" } };
  server({
    "GET /api/me": () => [401, {}],
    "POST /api/sessions": () => [401, wrong],
  });
  render(<Home />);
  await screen.findByRole("heading", { name: "Sign in to Citecast" });
  fireEvent.submit(
    screen.getByLabelText("Name").closest("form") as HTMLFormElement,
  );
  const told = await screen.findByRole("alert");
  expect(told.textContent).toBe("That name or password is not right.");
});

test("when Citecast cannot be reached, it says so and can try again [M6.2]", async () => {
  let up = false;
  server({
    "GET /api/me": () => (up ? [200, { name: "ana" }] : [503, {}]),
    "GET /api/episodes": () => [200, { episodes: [] }],
  });
  render(<Home />);
  await screen.findByText("We could not reach Citecast.");
  up = true;
  fireEvent.click(screen.getByRole("button", { name: "Try again" }));
  await waitFor(() =>
    expect(
      screen.getByRole("heading", { name: "Nothing to play yet" }),
    ).toBeDefined(),
  );
});
