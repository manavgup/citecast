import {
  act,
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
import { Documents } from "./documents";
import { Making as MakingPage } from "./making";
import { useLoaded } from "./parts";
import { Publish } from "./publish";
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
/** The width of the screen, and what listens to it. */
let wide = true;
let turned = () => {};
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
  told_ai: null,
  pages: 3,
  usable_words: 4000,
  confirmed: false,
  usable: true,
  newer: null,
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
  wide = true;
  window.matchMedia = (() => ({
    get matches() {
      return wide;
    },
    addEventListener: (_: string, changed: () => void) => (turned = changed),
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
  segment: `s-${id}`,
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

const scriptOf = (lines: ScriptLine[]): Script => ({
  chapters: [{ number: 1, title: "One", cut: [], lines }],
  claims: {},
  passages: { q: passage("q") },
  hashes: { script: "h", publication_me: "p" },
  approvals: {},
});
const SCRIPT = "GET /episode-versions/v/script";
const MAKING = "GET /episode-versions/v/making";
const openScript = async (lines: ScriptLine[], more: Partial<Making> = {}) => {
  answers[SCRIPT] = { body: scriptOf(lines) };
  answers[MAKING] = {
    body: now({ status: "ready", step: "done", outline: null, ...more }),
  };
  render(<ScriptReview version="v" />);
  await screen.findByText(`Line ${lines[0]!.id}.`);
};
const box = () => screen.getByLabelText<HTMLTextAreaElement>("Sentence 1");
const type = (value: string) => fireEvent.change(box(), { target: { value } });
const failedEdit = {
  id: "e1",
  state: "failed" as const,
  sentences: [{ text: "Wrong.", citations: ["q"] }],
  problems: [],
  suggestion: null,
};

test("only lines on the screen are approved together", async () => {
  await openScript([
    line("a"),
    line("b"),
    line("c", { state: "needs_you" }),
    line("d", { edit: failedEdit }),
  ]);
  const rest = () =>
    screen.queryByRole("button", { name: "Approve the rest of this chapter" });
  press("Needs you 2");
  expect(rest()).toBeNull();
  press("All");
  fireEvent.click(rest()!);
  await waitFor(() =>
    expect(calls()).toEqual([
      {
        call: "POST /episode-versions/v/chapters/1/approve",
        body: { lines: ["a", "b"] },
      },
    ]),
  );
});

test("the key A does only what the button could do", async () => {
  await openScript([line("a", { edit: failedEdit }), line("b")]);
  fireEvent.click(screen.getByText("Line a."));
  expect(screen.queryByRole("button", { name: "Approve" })).toBeNull();
  fireEvent.keyDown(document.body, { key: "a" });
  fireEvent.click(screen.getByText("Line b."));
  press("Edit");
  fireEvent.keyDown(screen.getByRole("button", { name: "Cancel" }), {
    key: "a",
  });
  expect(calls()).toEqual([]);
  press("Cancel");
  fireEvent.keyDown(document.body, { key: "a" });
  await waitFor(() => expect(calls()).toHaveLength(1));
});

test("what is typed in a line stays, whatever else happens", async () => {
  const checking = { ...failedEdit, state: "checking" as const };
  await openScript([line("a"), line("b"), line("c", { edit: checking })]);
  fireEvent.click(screen.getByText("Line a."));
  press("Edit");
  type("My words.");
  // The arrow keys do nothing on a button of the form.
  fireEvent.keyDown(screen.getByRole("button", { name: "Cancel" }), {
    key: "ArrowDown",
  });
  expect(box().value).toBe("My words.");
  // The phone is turned.
  act(() => {
    wide = false;
    turned();
  });
  expect(box().value).toBe("My words.");
  // Another line, and back.
  fireEvent.click(screen.getByText("Line b."));
  expect(screen.queryByLabelText("Sentence 1")).toBeNull();
  fireEvent.click(screen.getByText("Line a."));
  expect(box().value).toBe("My words.");
  // An older edit of this line passes, so the line gets another ID.
  answers[SCRIPT] = {
    body: scriptOf([line("a2", { segment: "s-a" }), line("b")]),
  };
  await screen.findByText("Line a2.", {}, { timeout: 4000 });
  expect(box().value).toBe("My words.");
});

test("slow answers are used, and never pile up", async () => {
  vi.useFakeTimers();
  try {
    let asked = 0;
    function Slow() {
      const { value } = useLoaded(
        async () => {
          const mine = ++asked;
          await new Promise((resolve) => setTimeout(resolve, 5000));
          return mine;
        },
        () => true,
      );
      return <p>Answer {value}</p>;
    }
    render(<Slow />);
    await act(() => vi.advanceTimersByTimeAsync(5100));
    screen.getByText("Answer 1");
    await act(() => vi.advanceTimersByTimeAsync(7100));
    screen.getByText("Answer 2");
    expect(asked).toBe(2);
  } finally {
    vi.useRealTimers();
  }
});

test("the page is loaded again when someone else changed it", async () => {
  await openScript([line("a"), line("b")]);
  answers["POST /episode-versions/v/chapters/1/approve"] = {
    status: 409,
    body: { detail: { code: "changed" } },
  };
  answers[SCRIPT] = { body: scriptOf([line("new"), line("b")]) };
  press("Approve all and listen");
  await screen.findByText("Line new.");
  screen.getByText(/Someone changed this meanwhile/);
  expect(push).not.toHaveBeenCalled();
});

test("settling a disagreement keeps the titles that were typed", async () => {
  answers[MAKING] = { body: now() };
  render(<MakingPage version="v" />);
  const title = await screen.findByLabelText<HTMLInputElement>("Title");
  fireEvent.change(title, { target: { value: "Changes " } });
  // A space at the end is not a change.
  expect(screen.queryByRole("button", { name: "Save changes" })).toBeNull();
  fireEvent.change(title, { target: { value: "Better" } });
  press("Rename chapter 1");
  fireEvent.change(screen.getByLabelText("Title of chapter 1"), {
    target: { value: "First" },
  });
  const settled = now({ hashes: { outline: "settled" } });
  settled.outline!.conflicts[0]!.settled = "a";
  answers[MAKING] = { body: settled };
  press("Use this one, from a.pdf");
  await screen.findByText("This one is used");
  expect(screen.getByLabelText<HTMLInputElement>("Title").value).toBe("Better");
  expect(
    screen.getByLabelText<HTMLInputElement>("Title of chapter 1").value,
  ).toBe("First");
});

test("a pronunciation stays typed when another need is solved", async () => {
  const word = { kind: "words", chapter: 2, words: ["OIDC"] };
  const at = (needs: Making["needs"]) => ({
    body: now({ step: "chapters", outline: null, needs }),
  });
  answers[MAKING] = at([{ kind: "line", count: 1 }, word]);
  render(<MakingPage version="v" />);
  const field = await screen.findByLabelText<HTMLInputElement>(/say it as/);
  fireEvent.change(field, { target: { value: "O I D C" } });
  answers[MAKING] = at([word]);
  await waitFor(() => expect(screen.queryByText(/1 line needs/)).toBeNull(), {
    timeout: 4000,
  });
  expect(screen.getByLabelText<HTMLInputElement>(/say it as/).value).toBe(
    "O I D C",
  );
});

test("more rules than fit: it says so, and there is no way on [M8.9]", async () => {
  answers["POST /collections/c/lengths"] = {
    body: { ...limits, shortest: 13, maximum: 4, rules_do_not_fit: true },
  };
  render(<Create />);
  fireEvent.change(await screen.findByLabelText(/What should listeners/), {
    target: { value: goal },
  });
  press("Next");
  await screen.findByText(/more rules than fit. Choose fewer documents/);
  const plan = screen.getByRole<HTMLButtonElement>("button", {
    name: "Plan the podcast",
  });
  expect(plan.disabled).toBe(true);
});

test("two quick presses make one podcast", async () => {
  await secondStep();
  const plan = screen.getByRole<HTMLButtonElement>("button", {
    name: "Plan the podcast",
  });
  act(() => {
    plan.click();
    plan.click();
  });
  await waitFor(() => expect(push).toHaveBeenCalled());
  // The next page is not open yet.
  fireEvent.click(plan);
  await act(() => Promise.resolve());
  expect(calls().filter(({ call }) => call === "POST /episodes")).toHaveLength(
    1,
  );
});

const openPublication = async (more: Partial<Making>) => {
  answers[SCRIPT] = { body: scriptOf([line("a")]) };
  answers[MAKING] = {
    body: now({ status: "ready", step: "done", outline: null, ...more }),
  };
  render(<Publish version="v" />);
  await screen.findByText("Who can hear it", { selector: "legend" });
};
const ben = [{ name: "ben", role: "reviewer" as const }];

test("a refusal is shown in the open dialog", async () => {
  await openPublication({ published: true });
  answers["POST /episodes/e/withdraw"] = { status: 500, body: {} };
  press("Withdraw");
  const dialog = screen.getByRole("dialog");
  fireEvent.click(within(dialog).getByRole("button", { name: "Withdraw" }));
  await within(dialog).findByText("That did not work. Try again.");
});

test("the only reviewer can be removed", async () => {
  await openPublication({ people: ben });
  fireEvent.change(screen.getByLabelText(/Who reviews it/), {
    target: { value: "" },
  });
  press("Save the names");
  await waitFor(() => expect(calls().at(-1)?.body).toEqual({ people: {} }));
});

test("only me means that nobody else has a role", async () => {
  await openPublication({
    people: ben,
    approvals: { script: { by: "ana", at: "2026-12-31", audience: null } },
    hashes: { publication_me: "p" },
  });
  fireEvent.click(screen.getByRole("radio", { name: /Only me/ }));
  screen.getByText(/ben can still open it/);
  press("Publish");
  await waitFor(() =>
    expect(calls()).toEqual([
      { call: "PUT /episodes/e/people", body: { people: {} } },
      {
        call: "POST /episode-versions/v/approvals",
        body: { kind: "publication", hash: "p", audience: "me" },
      },
    ]),
  );
});

test("a bad newer file is told, and another file replaces the same document", async () => {
  const [, two] = [1, 2].map((number) => ({ ...file("one"), number }));
  answers["GET /collections/c"] = {
    body: {
      id: "c",
      name: "Mine",
      documents: [
        file("one", {
          newer: { ...two, state: "not_added", problem: "damaged" },
        }),
      ],
    },
  };
  answers["GET /studio/episodes"] = { body: { episodes: [] } };
  const opened: string[] = [];
  class Request {
    upload = {};
    status = 422;
    responseText = JSON.stringify({ detail: { code: "unknown_kind" } });
    onload = () => {};
    open = (_: string, url: string) => opened.push(url);
    setRequestHeader() {}
    abort() {}
    send = () => queueMicrotask(() => this.onload());
  }
  vi.stubGlobal("XMLHttpRequest", Request);
  render(<Documents />);
  await screen.findByText(/The newer file was not added. This file is damaged/);
  screen.getByText("Ready");
  const choose = () =>
    fireEvent.change(screen.getByLabelText("Files to add"), {
      target: { files: [new File(["x"], "x.png")] },
    });
  press("Replace");
  choose();
  fireEvent.click(
    await screen.findByRole("button", { name: "Try another file" }),
  );
  choose();
  await waitFor(() =>
    expect(opened).toEqual(Array(2).fill("/api/documents/one/versions")),
  );
  // Over the limit: told at once, and nothing is sent.
  const large = new File(["x"], "large.pdf");
  Object.defineProperty(large, "size", { value: 50_000_001 });
  fireEvent.change(screen.getByLabelText("Files to add"), {
    target: { files: [large] },
  });
  await screen.findByText(/over 50 MB or 1,000 pages/);
  expect(opened).toHaveLength(2);
});
