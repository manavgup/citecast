"use client";

import {
  useCallback,
  useEffect,
  useRef,
  useState,
  type ReactNode,
} from "react";

import { ApiError } from "@/lib/api";
import { inWords, type ModelSet } from "@/lib/studio";
import type { Passage } from "@/lib/types";

const LOOK_AGAIN_MS = 2000;

/**
 * Loads something, and again while `again` says so and the page can be seen. It waits 2 seconds
 * after each answer, so that slow answers are used and never pile up.
 */
export function useLoaded<T>(
  load: () => Promise<T>,
  again: (value: T) => boolean = () => false,
) {
  const [value, setValue] = useState<T | null>(null);
  const [error, setError] = useState<unknown>(null);
  const how = useRef({ load, again });
  const newest = useRef(0);
  const running = useRef(0);
  useEffect(() => {
    how.current = { load, again };
  });
  const reload = useCallback(async () => {
    const mine = ++newest.current;
    running.current++;
    try {
      const found = await how.current.load();
      if (mine !== newest.current) return;
      setValue(found);
      setError(null);
    } catch (problem) {
      if (mine === newest.current) setError(problem);
    } finally {
      running.current--;
    }
  }, []);
  useEffect(() => {
    const loads = newest;
    void reload();
    // An answer that comes after the page has gone is not used.
    return () => void loads.current++;
  }, [reload]);
  const wait = value !== null && again(value);
  useEffect(() => {
    if (!wait) return;
    let timer = 0;
    let gone = false;
    const look = async () => {
      if (!document.hidden && !running.current) await reload();
      if (!gone) timer = window.setTimeout(look, LOOK_AGAIN_MS);
    };
    timer = window.setTimeout(look, LOOK_AGAIN_MS);
    return () => {
      gone = true;
      clearTimeout(timer);
    };
  }, [wait, reload]);
  return { value, error, reload };
}

/**
 * Runs one press at a time, and keeps what went wrong with it. `after` also runs when the API said
 * no, because then the page is often old, or half of the work was done.
 */
export function useAct(after?: () => unknown) {
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState("");
  // Two quick presses come before the page is drawn again, so `busy` is too late for the second.
  const running = useRef(false);
  const act = async (what: () => Promise<unknown>) => {
    if (running.current) return false;
    running.current = true;
    setBusy(true);
    setProblem("");
    try {
      await what();
      await after?.();
      return true;
    } catch (error) {
      setProblem(inWords(error));
      if (error instanceof ApiError) await after?.();
      return false;
    } finally {
      running.current = false;
      setBusy(false);
    }
  };
  return { busy, problem, act };
}

/** One short sound at a time: a voice, a line or a word. */
export function useSound() {
  const [heard, setHeard] = useState<string | null>(null);
  const audio = useRef<HTMLAudioElement | null>(null);
  const stop = useCallback(() => {
    audio.current?.pause();
    audio.current = null;
    setHeard(null);
  }, []);
  useEffect(() => () => audio.current?.pause(), []);
  const toggle = (key: string, url: string) => {
    const same = heard === key;
    stop();
    if (same) return;
    const sound = new Audio(`/api${url}`);
    const end = () => audio.current === sound && stop();
    sound.onended = end;
    sound.onerror = end;
    audio.current = sound;
    setHeard(key);
    sound.play().catch(end);
  };
  return { heard, toggle };
}

export function Alert({ children }: { children: ReactNode }) {
  return children ? (
    <div role="alert" className="alert">
      {children}
    </div>
  ) : null;
}

export function LoadProblem({
  what,
  error,
  onAgain,
}: {
  what: string;
  error: unknown;
  onAgain: () => unknown;
}) {
  return (
    <div role="alert" className="alert stack">
      <p>
        {what} {inWords(error)}
      </p>
      <div className="row">
        <button type="button" className="button" onClick={() => void onAgain()}>
          Try again
        </button>
      </div>
    </div>
  );
}

/** A page can never be mistaken for one that a real model wrote (GRD-014). */
export function TestModel() {
  return (
    <p className="test-model" role="note">
      Test model: the text is not real writing. Simple rules made it, not a
      language model.
    </p>
  );
}

export function ModelNote({ model }: { model: ModelSet }) {
  if (model.provider === "fake") return <TestModel />;
  if (!model.provider)
    return (
      <div className="alert stack">
        <b>No language model is set, so a podcast cannot be made.</b>
        <p>
          You can add documents now. To make a podcast, set{" "}
          <code>MODEL_PROVIDER</code>, <code>MODEL_ADDRESS</code>,{" "}
          <code>MODEL_NAME</code> and <code>MODEL_KEY</code> in the file{" "}
          <code>.env</code>, and start Citecast again.
        </p>
        {model.problem === "settings" && (
          <p className="quiet">
            A setting is missing or wrong. To see which one, run make
            model-check.
          </p>
        )}
      </div>
    );
  return (
    <p className="quiet">
      Language model: {model.model}. Text from your documents is sent to{" "}
      <b>{model.host}</b> when you make a podcast.
    </p>
  );
}

/** The browser's own dialog, so that the focus stays inside and Escape closes it. */
export function Dialog({
  title,
  onClose,
  children,
}: {
  title: string;
  onClose: () => void;
  children: ReactNode;
}) {
  const box = useRef<HTMLDialogElement>(null);
  useEffect(() => box.current?.showModal?.(), []);
  return (
    <dialog
      ref={box}
      className="dialog"
      aria-label={title}
      onCancel={(event) => {
        event.preventDefault();
        onClose();
      }}
    >
      <h2>{title}</h2>
      {children}
    </dialog>
  );
}

export function Marked({ text, mark }: { text: string; mark?: number[] }) {
  if (!mark) return <>{text}</>;
  // The API counts characters. JavaScript counts some of them as two.
  const letters = Array.from(text);
  const [first = 0, past = 0] = mark;
  const part = (from: number, to?: number) => letters.slice(from, to).join("");
  return (
    <>
      {part(0, first)}
      <mark>{part(first, past)}</mark>
      {part(past)}
    </>
  );
}

/** Where a passage is. A Word or text file has no pages, so only its heading is shown. */
export const place = (passage: Pick<Passage, "source" | "page" | "heading">) =>
  [
    passage.source,
    passage.page && `page ${passage.page}`,
    passage.heading !== passage.source && passage.heading,
  ]
    .filter(Boolean)
    .join(" · ");

export function PassageCard({
  passage,
  onOpen,
}: {
  passage: Passage;
  onOpen?: (quote: string) => void;
}) {
  return (
    <div className="passage">
      <p className="quiet">{place(passage)}</p>
      <blockquote>
        <Marked text={passage.text} mark={passage.mark} />
      </blockquote>
      {onOpen && (
        <button
          type="button"
          className="plain link"
          onClick={() => onOpen(passage.id)}
        >
          Show the whole page
        </button>
      )}
    </div>
  );
}
