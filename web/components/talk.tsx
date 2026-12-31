"use client";

import { useEffect, useRef, useState } from "react";

import { api } from "@/lib/api";
import { LONGEST_MS, record, type Recorder } from "@/lib/recorder";
import type { Session, Talk as Place } from "@/lib/session";
import { clock } from "@/lib/timeline";

/** Shorter than this is a tap, which starts. A longer press ends when it is let go. */
const TAP_MS = 400;
const POLL_MS = 300;
const GIVE_UP_MS = 45_000;

type State =
  | { kind: "idle" }
  | { kind: "opening" }
  | { kind: "recording" }
  | { kind: "writing" }
  | { kind: "unsure"; text: string }
  | { kind: "nothing" }
  | { kind: "failed" }
  | { kind: "refused" };

const wait = (ms: number) => new Promise((done) => setTimeout(done, ms));

/** A spoken question, from the press to the text (ES-10 sections 11 and 12). */
export function Talk({
  session,
  branch,
  onOpen,
  onType,
}: {
  session: Session;
  branch: string;
  /** Something is shown in place of the question box. */
  onOpen: (open: boolean) => void;
  onType: () => void;
}) {
  const [state, setState] = useState<State>({ kind: "idle" });
  const [seconds, setSeconds] = useState(0);
  const place = useRef<Place | null>(null);
  const recorder = useRef<Recorder | null>(null);
  const clip = useRef<string | null>(null);
  /** Goes up at each start and cancel, so that what belongs to an earlier try is dropped. */
  const turn = useRef(0);
  const released = useRef(false);
  const pressed = useRef(0);

  const go = (next: State) => {
    setState(next);
    onOpen(!["idle", "refused"].includes(next.kind));
  };

  const forget = () => {
    turn.current++;
    recorder.current?.cancel();
    recorder.current = null;
    if (clip.current) void api.forgetClip(clip.current).catch(() => {});
    clip.current = null;
  };

  /** On with the podcast, if it played. */
  const leave = (next: State = { kind: "idle" }) => {
    forget();
    go(next);
    if (place.current) session.talked(place.current);
    place.current = null;
  };

  const start = async () => {
    // First of all, so that it is silent before the browser does anything else.
    place.current ??= session.talk();
    if (!place.current) return;
    forget();
    const mine = turn.current;
    go({ kind: "opening" });
    try {
      const made = await record();
      if (turn.current !== mine) return made.cancel();
      recorder.current = made;
    } catch {
      if (turn.current !== mine) return;
      leave({ kind: "refused" });
      return onType();
    }
    setSeconds(0);
    go({ kind: "recording" });
    // Let go while the browser asked for the microphone.
    if (released.current) void finish();
  };

  const finish = async () => {
    const made = recorder.current;
    if (!made) return;
    recorder.current = null;
    const mine = turn.current;
    go({ kind: "writing" });
    try {
      const recording = await made.stop();
      if (turn.current !== mine) return;
      const id = await api.sendClip(branch, recording);
      if (turn.current !== mine) return void api.forgetClip(id).catch(() => {});
      clip.current = id;
      const end = Date.now() + GIVE_UP_MS;
      for (;;) {
        const found = await api.clip(id);
        if (turn.current !== mine) return;
        if (found.state === "heard") return ask(found.text ?? "");
        if (found.state === "unsure")
          return go({ kind: "unsure", text: found.text ?? "" });
        if (found.state === "nothing_heard") return go({ kind: "nothing" });
        if (found.state === "failed" || Date.now() > end) throw new Error();
        await wait(POLL_MS);
      }
    } catch {
      if (turn.current === mine) go({ kind: "failed" });
    }
  };

  const ask = (text: string) => {
    const from = place.current;
    forget();
    place.current = null;
    go({ kind: "idle" });
    if (from) void session.ask(text, from);
  };

  useEffect(() => {
    if (state.kind !== "recording") return;
    const from = Date.now();
    const tick = setInterval(() => {
      setSeconds((Date.now() - from) / 1000);
      if (Date.now() - from >= LONGEST_MS) void finish();
    }, 250);
    return () => clearInterval(tick);
    // eslint-disable-next-line react-hooks/exhaustive-deps -- only when recording starts or ends
  }, [state.kind]);

  // The page closes: the microphone is let go, and the recording is thrown away.
  useEffect(() => () => forget(), []);

  // The part with the focus has gone from the page, so the next one gets it.
  const box = useRef<HTMLDivElement>(null);
  const before = useRef(state.kind);
  useEffect(() => {
    if (before.current === state.kind) return;
    before.current = state.kind;
    const lost = document.activeElement === document.body;
    if (lost || state.kind === "recording")
      box.current?.querySelector<HTMLElement>("[data-first]")?.focus();
  }, [state.kind]);

  const button = (
    label: string,
    run: () => void,
    look = "button",
    first = false,
  ) => (
    <button
      type="button"
      className={look}
      onClick={run}
      data-first={first || undefined}
    >
      {label}
    </button>
  );
  const again = () => {
    released.current = false;
    void start();
  };
  const type = () => {
    leave();
    onType();
  };

  const view = () => {
    switch (state.kind) {
      case "idle":
      case "refused":
        return (
          <>
            {state.kind === "refused" && (
              <div className="notice" role="status">
                <div className="row">
                  <span className="tag amber">No microphone</span>
                  <b>The browser did not allow the microphone</b>
                </div>
                <p>
                  Type your question instead, or allow the microphone in the
                  browser&apos;s settings for this site.
                </p>
                <div className="row">
                  {button("Close", () => go({ kind: "idle" }))}
                </div>
              </div>
            )}
            <div className="talk">
              <button
                type="button"
                className="button"
                data-first
                onPointerDown={(event) => {
                  if (event.button) return;
                  // When it happened, not when a busy page got to it.
                  pressed.current = event.timeStamp;
                  released.current = false;
                  const over = new AbortController();
                  const up = (end: Event) => {
                    over.abort();
                    // The phone took the touch away. "Done" is on the screen.
                    if (end.type === "pointercancel") return;
                    if (end.timeStamp - pressed.current < TAP_MS) return;
                    released.current = true;
                    void finish();
                  };
                  for (const end of ["pointerup", "pointercancel"])
                    window.addEventListener(end, up, { signal: over.signal });
                  void start();
                }}
                onClick={(event) => {
                  // From the keyboard. A pointer has started it already.
                  if (event.detail === 0) again();
                }}
              >
                Talk
              </button>
              <span className="quiet">
                Your recording is deleted as soon as it is turned into text.
              </span>
            </div>
          </>
        );
      case "opening":
      case "recording":
        return (
          <div className="notice recording" role="status">
            <div className="row">
              <span className="dot" aria-hidden="true" />
              <b>Listening. The podcast is paused.</b>
              <span className="quiet" aria-hidden="true">
                {clock(seconds)}
              </span>
            </div>
            <div className="row">
              <button
                type="button"
                className="primary"
                data-first={state.kind === "recording" || undefined}
                disabled={state.kind === "opening"}
                onClick={() => void finish()}
              >
                Done
              </button>
              {button(
                "Cancel",
                () => leave(),
                "button",
                state.kind === "opening",
              )}
            </div>
            <p className="quiet">
              Your recording is deleted as soon as it is turned into text.
            </p>
          </div>
        );
      case "writing":
        return (
          <div className="notice" role="status">
            <b>Writing down your question</b>
            <div className="row">
              {button("Cancel", () => leave(), "button", true)}
            </div>
          </div>
        );
      case "unsure":
        return (
          <form
            className="notice confirm"
            onSubmit={(event) => {
              event.preventDefault();
              if (state.text.trim()) ask(state.text);
            }}
          >
            <label htmlFor="heard">
              <b>Is this what you asked?</b>
            </label>
            <input
              id="heard"
              autoFocus
              maxLength={1000}
              value={state.text}
              onChange={(event) =>
                setState({ kind: "unsure", text: event.target.value })
              }
            />
            <div className="row">
              <button className="primary" disabled={!state.text.trim()}>
                Ask this
              </button>
              {button("Try again", again)}
              {button("Cancel", () => leave())}
            </div>
          </form>
        );
      default:
        return (
          <div className="notice" role="status">
            <b>
              {state.kind === "nothing"
                ? "We did not hear a question."
                : "Your question could not be written down."}
            </b>
            <div className="row">
              {button("Try again", again, "primary", true)}
              {button("Type instead", type)}
            </div>
          </div>
        );
    }
  };
  return (
    <div ref={box} style={{ display: "contents" }}>
      {view()}
    </div>
  );
}
