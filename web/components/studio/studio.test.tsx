import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";

import type { Making, Script, ScriptLine } from "@/lib/studio";
import { Create } from "./create";
import { Making as MakingPage } from "./making";
import { ScriptReview } from "./script";

const push = vi.fn();
vi.mock("next/navigation", () => ({
  useRouter: () => ({ push }),
  useSearchParams: () => new URLSearchParams(),
}));

type Answer = { status?: number; body?: unknown };
/** By "METHOD /path". Everything sent is kept, to be looked at. */
let answers: Record<string, Answer>;
let sent: { call: string; body: unknown }[];
const press = (name: string | RegExp) =>
  fireEvent.click(screen.getByRole("button", { name }));
const calls = () => sent.filter(({ call }) => !call.startsWith("GET"));

const file = (id: string, more = {}) => ({
  id,
  name: `${id}.pdf`,
  version_id: `v-${id}`,
  number: 1,
  kind: "pdf",
  state: "ready",
  problem: null,
  missing: [],
  pages: 3,
  usable_words: 4000,
  confirmed: false,
  usable: true,
  ...more,
});
const limits = {
  usable_words: 25_000,
  brief: 17,
  standard: 42,
  shortest: 17,
  maximum: 100,
  estimated: true,
  reason: "words",
  rules_do_not_fit: false,
};

beforeEach(() => {
  sent = [];
  push.mockReset();
  window.scrollTo = vi.fn() as never;
  HTMLElement.prototype.scrollIntoView = vi.fn();
  // jsdom has no dialogs yet.
  HTMLDialogElement.prototype.showModal = function () {
    this.open = true;
  };
  window.matchMedia = (() => ({
    matches: true,
    addEventListener() {},
    removeEventListener() {},
  })) as never;
  answers = {
    "GET /collections": { body: { collections: [{ id: "c", name: "Mine" }] } },
    "GET /collections/c": {
      body: {
        id: "c",
        name: "Mine",
        documents: [
          file("one"),
          file("scan", { state: "not_added", usable: false }),
        ],
      },
    },
    "GET /studio/choices": {
      body: {
        personas: [
          { id: "engineering", label: "Engineering", about: "How" },
          { id: "business", label: "Business", about: "What for" },
        ],
        formats: [
          { id: "explainer", label: "Explainer", about: "One idea" },
          { id: "what_changed", label: "What changed", about: "Old, new" },
        ],
        tones: [{ id: "conversational", label: "Conversational" }],
        voices: [
          { id: "warm", label: "Warm" },
          { id: "bright", label: "Bright" },
        ],
        default_voices: { host_a: "warm", host_b: "bright" },
        model: { provider: "openai_compatible", model: "m", host: "ai.test" },
      },
    },
    "GET /voices": { body: { voices: [] } },
    "POST /collections/c/lengths": { body: limits },
    "POST /episodes": { body: { episode_version_id: "made" } },
  };
  vi.stubGlobal("fetch", (url: string, init: RequestInit) => {
    const call = `${init.method} ${url.replace("/api", "")}`;
    sent.push({ call, body: JSON.parse((init.body as string) ?? "null") });
    const { status = 200, body } = answers[call] ?? { status: 204 };
    return Promise.resolve(
      new Response(status === 204 ? null : JSON.stringify(body), { status }),
    );
  });
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const goal = "Follow a change to its release";
const secondStep = async () => {
  render(<Create />);
  fireEvent.change(await screen.findByLabelText(/What should listeners/), {
    target: { value: goal },
  });
  press("Next");
  await screen.findByText("How long?");
};

test("a goal is asked for, and only usable documents can be chosen [M8.8]", async () => {
  render(<Create />);
  const field = await screen.findByLabelText(/What should listeners/);
  expect(
    screen.getByRole<HTMLInputElement>("checkbox", { name: /scan/ }).disabled,
  ).toBe(true);
  await waitFor(() => expect(document.activeElement?.tagName).toBe("H1"));
  press("Next");
  screen.getByText("Write a goal first. It decides what the podcast covers.");
  expect(document.activeElement).toBe(field);
  expect(calls()).toEqual([]);
  fireEvent.change(field, { target: { value: goal } });
  fireEvent.click(screen.getByRole("radio", { name: /Business/ }));
  press("Next");
  await screen.findByText("How long?");
  expect(calls().at(-1)?.body).toEqual({
    documents: ["v-one"],
    persona: "business",
  });
  // Going back keeps the choices.
  press("Back");
  expect(
    screen.getByLabelText<HTMLTextAreaElement>(/What should listeners/).value,
  ).toBe(goal);
});

test("without a model nothing can be started [M8.8]", async () => {
  const { body } = answers["GET /studio/choices"]!;
  answers["GET /studio/choices"] = {
    body: { ...(body as object), model: { provider: null, problem: "none" } },
  };
  render(<Create />);
  await screen.findByText(/No language model is set/);
  expect(screen.queryByRole("button", { name: "Next" })).toBeNull();
});

test("format, length and two voices are chosen and sent [M8.9]", async () => {
  await secondStep();
  fireEvent.click(screen.getByRole("radio", { name: /What changed/ }));
  const typed = screen.getByLabelText<HTMLInputElement>("Minutes");
  expect(typed.value).toBe("42");
  fireEvent.change(typed, { target: { value: "101" } });
  screen.getByText("Choose from 17 to 100 minutes.");
  fireEvent.change(typed, { target: { value: "90" } });
  screen.getByText("This will be a series of 2 episodes.");
  screen.getByText(/will be sent to ai.test/);
  fireEvent.change(screen.getByLabelText("Host A"), {
    target: { value: "bright" },
  });
  screen.getByText("Choose two different voices.");
  const plan = screen.getByRole<HTMLButtonElement>("button", {
    name: "Plan the podcast",
  });
  expect(plan.disabled).toBe(true);
  fireEvent.change(screen.getByLabelText("Host A"), {
    target: { value: "warm" },
  });
  fireEvent.click(plan);
  await waitFor(() => expect(push).toHaveBeenCalledWith("/studio/made"));
  expect(calls().at(-1)?.body).toMatchObject({
    documents: ["v-one"],
    goal,
    template: "what_changed",
    voices: { host_a: "warm", host_b: "bright" },
    minutes: 90,
  });
});

test("too little text is told, and there is no way on [M8.9]", async () => {
  answers["POST /collections/c/lengths"] = {
    status: 422,
    body: { detail: { code: "too_little_text" } },
  };
  render(<Create />);
  fireEvent.change(await screen.findByLabelText(/What should listeners/), {
    target: { value: goal },
  });
  press("Next");
  await screen.findByText(/There is not enough text for a podcast/);
  expect(screen.queryByRole("button", { name: /Plan/ })).toBeNull();
});

const passage = (id: string) => ({
  id,
  heading: "Rules",
  text: `The ${id} rule`,
  page: 2,
  source: `${id}.pdf`,
  url: null,
  mark: [4, 5] as [number, number],
});
const claim = (id: string) => ({
  id,
  statement: `Rule ${id}`,
  conditions: [],
  must_keep: true,
  document: `${id}.pdf`,
  heading: null,
  page: 2,
  passage: passage(id),
});
const now = (more: Partial<Making> = {}): Making => ({
  episode_id: "e",
  episode_version_id: "v",
  number: 1,
  title: "Changes",
  mine: true,
  published: false,
  withdrawn: false,
  part: 1,
  parts: 1,
  goal,
  persona: "engineering",
  template: "explainer",
  voices: { host_a: "warm", host_b: "bright" },
  test_model: false,
  host: "ai.test",
  documents: [],
  status: "needs_you",
  step: "outline",
  needs: [],
  claims_read: { done: 1, of: 1 },
  limits: null,
  outline: {
    minutes: 12,
    parts: [2],
    chapters: [1, 2].map((number) => ({
      number,
      title: `Title ${number}`,
      serves_goal: "",
      minutes: 6,
      claims: [],
    })),
    not_supported: ["The documents give no costs."],
    notes: [{ code: "lowered", wanted: 40, minutes: 12 }],
    coverage: [],
    conflicts: [
      {
        id: "k",
        about: "How long",
        must_keep: true,
        settled: null,
        settled_by: null,
        settled_at: null,
        a: claim("a"),
        b: claim("b"),
      },
    ],
  },
  chapters: [],
  duration_ms: 0,
  approvals: {},
  hashes: { outline: "seen" },
  people: [],
  label: null,
  ...more,
});

test("an outline is settled, changed and then approved as it was seen [M8.10]", async () => {
  const path = "GET /episode-versions/v/making";
  answers[path] = { body: now() };
  render(<MakingPage version="v" />);
  const approve = () =>
    screen.getByRole<HTMLButtonElement>("button", { name: /^Approve/ });
  await screen.findByText("Two documents disagree on a rule");
  expect(approve().disabled).toBe(true);
  screen.getByText("The documents hold enough for 12 minutes, not 40.");
  screen.getByText("The documents give no costs.");
  const settled = now();
  settled.outline!.conflicts[0]!.settled = "b";
  settled.hashes = { outline: "settled" };
  answers[path] = { body: settled };
  press("Use this one, from b.pdf");
  await waitFor(() => expect(approve().disabled).toBe(false));
  expect(calls().at(-1)).toEqual({
    call: "POST /conflicts/k",
    body: { settled: "b" },
  });

  press("Move chapter 2 up");
  // What is on the screen is not what would be approved, so it is saved first.
  expect(screen.queryByRole("button", { name: /^Approve/ })).toBeNull();
  press("Save changes");
  await waitFor(() =>
    expect(calls().at(-1)?.body).toEqual({
      title: "Changes",
      chapters: [
        { number: 2, title: "Title 2" },
        { number: 1, title: "Title 1" },
      ],
    }),
  );
  await waitFor(() =>
    expect(
      screen.getByRole<HTMLButtonElement>("button", { name: "Undo" }).disabled,
    ).toBe(false),
  );
  press("Undo");
  fireEvent.click(approve());
  await waitFor(() =>
    expect(calls().at(-1)).toEqual({
      call: "POST /episode-versions/v/approvals",
      body: { kind: "outline", hash: "settled" },
    }),
  );
});

const line = (id: string, more: Partial<ScriptLine> = {}): ScriptLine => ({
  id,
  speaker_id: "host_a",
  sentences: [{ id: "s1", text: `Line ${id}.`, citations: ["q"] }],
  factual: true,
  fixed: false,
  state: "checked",
  problems: [],
  warnings: [],
  suggestion: null,
  claims: [],
  approved_by: [],
  overruled: [],
  render: null,
  edit: null,
  ...more,
});

test("a line is approved, edited, cut, or takes the suggestion [M8.13]", async () => {
  const script: Script = {
    chapters: [
      {
        number: 1,
        title: "One",
        cut: [],
        lines: [
          line("first"),
          line("second", {
            state: "needs_you",
            problems: [{ sentence: "s1", code: "number", detail: "3" }],
            suggestion: [{ text: "It is 2.", citations: ["q"] }],
          }),
        ],
      },
    ],
    claims: {},
    passages: { q: passage("q") },
    hashes: { script: "h" },
    approvals: {},
  };
  answers["GET /episode-versions/v/script"] = { body: script };
  answers["GET /episode-versions/v/making"] = {
    body: now({ step: "done", outline: null }),
  };
  answers["PUT /episode-versions/v/lines/first"] = { body: { line: "new" } };
  answers["PUT /episode-versions/v/lines/second"] = { body: { line: "new" } };
  render(<ScriptReview version="v" />);
  fireEvent.click(await screen.findByText("Line first."));
  const panel = () => screen.getByRole("region", { name: "The chosen line" });
  const inPanel = (name: string) =>
    within(panel()).getByRole<HTMLButtonElement>("button", { name });
  const last = async (call: string, body: unknown = null) => {
    await waitFor(() =>
      expect(calls().at(-1)).toEqual({
        call: `${call.split(" ")[0]} /episode-versions/v/lines/${call.split(" ")[1]}`,
        body,
      }),
    );
    // The answer has come, so the next press counts.
    await waitFor(() => expect(inPanel("Cut").disabled).toBe(false));
  };
  within(panel()).getByText("q.pdf · page 2 · Rules");
  fireEvent.click(inPanel("Approve"));
  await last("POST first/approve");
  fireEvent.keyDown(document.body, { key: "e" });
  fireEvent.change(within(panel()).getByLabelText("Sentence 1"), {
    target: { value: "Other words." },
  });
  fireEvent.click(inPanel("Save and check"));
  await last("PUT first", {
    sentences: [{ text: "Other words.", citations: ["q"] }],
  });
  fireEvent.click(inPanel("Cut"));
  press("Cut the line");
  await last("POST first/cut");

  fireEvent.keyDown(document.body, { key: "ArrowDown" });
  within(panel()).getByText("“3” is not in the source.");
  expect(within(panel()).queryByRole("button", { name: "Approve" })).toBeNull();
  fireEvent.click(inPanel("Use this wording"));
  await last("PUT second", {
    sentences: [{ text: "It is 2.", citations: ["q"] }],
  });
  expect(
    screen.getByRole<HTMLButtonElement>("button", {
      name: "Approve the script",
    }).disabled,
  ).toBe(true);
});
