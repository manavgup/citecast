import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
} from "@testing-library/react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";

import { api } from "@/lib/api";
import { record } from "@/lib/recorder";
import { playlist } from "@/lib/samples";
import type { Session, Snapshot } from "@/lib/session";
import type { Clip, Playlist } from "@/lib/types";
import { AskBox } from "./ask-box";

vi.mock("@/lib/recorder", () => ({ record: vi.fn(), LONGEST_MS: 29_500 }));

const place = { anchor: { sentence_id: "s1" }, playing: true };
const order: string[] = [];
let found: Clip;
let recorder: { stop: () => Promise<Blob>; cancel: () => void };

beforeEach(() => {
  order.length = 0;
  found = { state: "heard", text: "What is it?" };
  recorder = { stop: vi.fn(async () => new Blob(["x"])), cancel: vi.fn() };
  vi.mocked(record).mockImplementation(async () => {
    order.push("microphone");
    return recorder;
  });
  vi.spyOn(api, "sendClip").mockResolvedValue("clip");
  vi.spyOn(api, "clip").mockImplementation(async () => found);
  vi.spyOn(api, "forgetClip").mockResolvedValue(undefined);
});
afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

const show = (change: Partial<Playlist> = { voice: true }) => {
  const session = {
    talk: vi.fn(() => {
      order.push("silent");
      return place;
    }),
    talked: vi.fn(),
    ask: vi.fn(),
  };
  const now = {
    problem: null,
    notice: null,
    playlist: { ...playlist(), ...change },
  } as unknown as Snapshot;
  render(<AskBox session={session as unknown as Session} now={now} />);
  return session;
};
const press = async (name: string) => {
  const button = screen.getByRole("button", { name });
  await act(async () => {
    fireEvent.click(button);
  });
};

const at = (timeStamp: number, name: string, on: Element | Window) => {
  const event = new MouseEvent(name, { bubbles: true, button: 0 });
  Object.defineProperty(event, "timeStamp", { value: timeStamp });
  fireEvent(on, event);
};

test("talk pauses first, and what was heard is asked where it was pressed [M9.7]", async () => {
  const session = show();
  screen.getByText(/deleted as soon as it is turned into text/);
  await press("Talk");
  expect(order).toEqual(["silent", "microphone"]);
  screen.getByText("Listening. The podcast is paused.");
  expect(screen.queryByRole("textbox")).toBeNull();
  await press("Done");
  expect(session.ask).toHaveBeenCalledWith("What is it?", place);
  screen.getByRole("textbox", { name: "Your question" });
});

test("hold to talk, and let go to send [M9.7]", async () => {
  const session = show();
  await act(async () => {
    at(1000, "pointerdown", screen.getByRole("button", { name: "Talk" }));
  });
  await act(async () => {
    at(3000, "pointerup", window);
  });
  expect(session.ask).toHaveBeenCalledWith("What is it?", place);
});

test("a touch that the phone takes away goes on until “Done” [M9.7]", async () => {
  const session = show();
  await act(async () => {
    at(1000, "pointerdown", screen.getByRole("button", { name: "Talk" }));
  });
  await act(async () => {
    at(3000, "pointercancel", window);
    at(3001, "pointerup", window);
  });
  expect(session.ask).not.toHaveBeenCalled();
  screen.getByRole("button", { name: "Done" });
});

test("if it is unsure, the listener can correct the text first [M9.7]", async () => {
  found = { state: "unsure", text: "What is the Knight team?" };
  const session = show();
  await press("Talk");
  await press("Done");
  const box = screen.getByLabelText("Is this what you asked?");
  expect(session.ask).not.toHaveBeenCalled();
  fireEvent.change(box, { target: { value: "What is the night team?" } });
  await press("Ask this");
  expect(session.ask).toHaveBeenCalledWith("What is the night team?", place);
});

test.each(["Cancel", "Try again"])(
  "“%s” deletes what was recorded [M9.7]",
  async (name) => {
    found = { state: "unsure", text: "What?" };
    const session = show();
    await press("Talk");
    await press("Done");
    await press(name);
    expect(api.forgetClip).toHaveBeenCalledWith("clip");
    expect(session.ask).not.toHaveBeenCalled();
    expect(session.talked).toHaveBeenCalledTimes(name === "Cancel" ? 1 : 0);
    expect(session.talk).toHaveBeenCalledOnce();
  },
);

test("nothing heard, and a recording that fails [M9.7]", async () => {
  found = { state: "nothing_heard", text: null };
  const session = show();
  await press("Talk");
  await press("Done");
  screen.getByText("We did not hear a question.");
  found = { state: "failed", text: null };
  await press("Try again");
  await press("Done");
  screen.getByText("Your question could not be written down.");
  await press("Type instead");
  expect(session.talked).toHaveBeenCalledOnce();
  screen.getByRole("textbox", { name: "Your question" });
});

test("the microphone is refused: it plays on, says so, and typing is ready [M6.14]", async () => {
  vi.mocked(record).mockRejectedValue(new DOMException("", "NotAllowedError"));
  const session = show();
  await press("Talk");
  expect(session.talked).toHaveBeenCalledWith(place);
  screen.getByText("The browser did not allow the microphone");
  const box = screen.getByRole("textbox", { name: "Your question" });
  await act(() => new Promise((done) => setTimeout(done, 5)));
  expect(document.activeElement).toBe(box);
});

test("without a transcriber there is no talk button [M9.7]", () => {
  show({ voice: false });
  expect(screen.queryByRole("button", { name: "Talk" })).toBeNull();
  screen.getByRole("textbox", { name: "Your question" });
});

test.each([
  ["off", "Questions are switched off for this episode."],
  ["no_model", "Questions need a language model, and none is set."],
] as const)("questions are %s [M9.16] [T-ASK-11]", (asking, words) => {
  show({ asking, voice: true });
  screen.getByText(words);
  expect(screen.queryByRole("textbox")).toBeNull();
  expect(screen.queryByRole("button", { name: "Talk" })).toBeNull();
});

test("the keyboard stays with what is shown [M9.7]", async () => {
  show();
  screen.getByRole("button", { name: "Talk" }).focus();
  await press("Talk");
  expect(document.activeElement?.textContent).toBe("Done");
  found = { state: "nothing_heard", text: null };
  await press("Done");
  expect(document.activeElement?.textContent).toBe("Try again");
});

test("“Edit question” on an ended question leaves the next one alone", async () => {
  const session = { cancel: vi.fn(), dismiss: vi.fn() };
  const notice = { kind: "not_covered", text: "One?", said: "No." };
  const now = { problem: null, notice, playlist: playlist() };
  render(
    <AskBox
      session={session as unknown as Session}
      now={now as unknown as Snapshot}
    />,
  );
  await press("Edit question");
  expect(session.cancel).not.toHaveBeenCalled();
  expect(session.dismiss).toHaveBeenCalled();
  expect(screen.getByDisplayValue("One?")).toBeDefined();
});

test.each([
  [true, "Checked against sources by AI. Not expert-reviewed."],
  [false, "Example answer"],
])("an answer with only text has its label too [PLY-017]", (made, label) => {
  const notice = { kind: "text_only", text: "One?", said: "A.", question: "q" };
  const now = {
    problem: null,
    notice,
    playlist: { ...playlist(), made_from_documents: made },
  };
  render(
    <AskBox
      session={{} as unknown as Session}
      now={now as unknown as Snapshot}
    />,
  );
  expect(screen.getByText(label, { exact: false })).toBeDefined();
});
