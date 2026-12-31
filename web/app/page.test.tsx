import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import userEvent from "@testing-library/user-event";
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

const started = {
  id: "one",
  title: "Sample",
  about: "",
  chapters: 3,
  duration_ms: 251_000,
  percent: 40,
};

const fresh = { ...started, id: "two", title: "Another", percent: null };

test("someone who is not signed in sees the form, then their episodes [M6.2]", async () => {
  let signedIn = false;
  server({
    "GET /api/me": () => (signedIn ? [200, { name: "ana" }] : [401, {}]),
    "POST /api/sessions": () => {
      signedIn = true;
      return [204, null];
    },
    "GET /api/episodes": () => [200, { episodes: [started] }],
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

test("sign-in, sample episodes and Resume [PLY-006] [PLY-020] [M6.2]", async () => {
  const user = userEvent.setup();
  let signedIn = false;
  server({
    "GET /api/me": () => (signedIn ? [200, { name: "ana" }] : [401, {}]),
    "POST /api/sessions": () => {
      signedIn = true;
      return [204, null];
    },
    "GET /api/episodes": () => [200, { episodes: [fresh, started] }],
  });
  render(<Home />);
  await screen.findByRole("heading", { name: "Sign in to Citecast" });
  expect(document.activeElement).toBe(screen.getByLabelText("Name"));
  await user.keyboard("ana");
  await user.tab();
  expect(document.activeElement).toBe(screen.getByLabelText("Password"));
  await user.keyboard("secret");
  await user.tab();
  expect(document.activeElement).toBe(
    screen.getByRole("button", { name: "Sign in" }),
  );
  await user.keyboard("{Enter}");

  const play = await screen.findByRole("link", { name: "Play Another" });
  const resume = screen.getByRole("link", { name: "Resume Sample" });
  expect(play.getAttribute("href")).toBe("/listen/two");
  expect(resume.getAttribute("href")).toBe("/listen/one");
  expect(screen.getByText("Not started")).toBeDefined();
  expect(screen.getByText("In progress, 40%")).toBeDefined();
  expect(screen.getAllByText("AI-generated")).toHaveLength(2);

  await user.tab();
  while (document.activeElement !== resume) await user.tab();
  expect(document.activeElement).toBe(resume);
});

test("when the episode list cannot load, Try again fetches it [M6.2]", async () => {
  let ready = false;
  server({
    "GET /api/me": () => [200, { name: "ana" }],
    "GET /api/episodes": () =>
      ready ? [200, { episodes: [started] }] : [503, {}],
  });
  render(<Home />);
  await screen.findByText("Your episodes could not load.");
  ready = true;
  fireEvent.click(screen.getByRole("button", { name: "Try again" }));
  expect(
    await screen.findByRole("link", { name: "Resume Sample" }),
  ).toBeDefined();
});
