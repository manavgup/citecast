"use client";

import {
  Fragment,
  memo,
  useEffect,
  useRef,
  useState,
  type KeyboardEvent,
} from "react";

import type { Playlist } from "@/lib/types";

import type { Session, Snapshot } from "@/lib/session";
import { clock, timingsMissing, type Line } from "@/lib/timeline";
import type { Passage } from "@/lib/types";

import { AnswerLabel } from "./answer-label";
import { Button, Tag } from "./ui";

export const SPEAKERS: Record<string, string> = {
  host_a: "Host A",
  host_b: "Host B",
};

/** A rule and its condition are two quotes, often from one page. One link to it is enough. */
function onePerPage(cites: string[], passages: Playlist["passages"]) {
  const page = (id: string) => {
    const at = passages[id];
    return at?.mark && at.page ? `${at.source} ${at.page}` : id;
  };
  return cites.filter(
    (id, n) => cites.findIndex((one) => page(one) === page(id)) === n,
  );
}

/** Neighbouring sentences by one speaker, shown as one paragraph. */
type Turn = { first: number; lines: Line[] };
type Block =
  | { kind: "turn"; turn: Turn }
  | { kind: "answer"; question: string; turns: Turn[] };

function blocks(lines: Line[]): Block[] {
  const result: Block[] = [];
  lines.forEach((line, n) => {
    const before = lines[n - 1];
    const joins =
      before?.segment === line.segment && before.question === line.question;
    let last = result.at(-1);
    if (line.question) {
      // A follow-up is shown inside the question it follows.
      const inThread =
        last?.kind === "answer" &&
        before?.question &&
        before.origin !== "bridge";
      if (!inThread) {
        last = { kind: "answer", question: line.question, turns: [] };
        result.push(last);
      }
      if (last?.kind !== "answer") return;
      const turn = last.turns.at(-1);
      if (joins && turn) turn.lines.push(line);
      else last.turns.push({ first: n, lines: [line] });
    } else if (joins && last?.kind === "turn") {
      last.turn.lines.push(line);
    } else {
      result.push({ kind: "turn", turn: { first: n, lines: [line] } });
    }
  });
  return result;
}

/** Brings the spoken word between the play controls and the question box, if it is not there. */
function follow(box: HTMLElement | null) {
  const turn = box?.querySelector(".turn.now")?.getBoundingClientRect();
  const word = box?.querySelector(".turn.now .w.on")?.getBoundingClientRect();
  if (!turn || !word) return false;
  const top = document.querySelector(".deck")?.getBoundingClientRect().bottom;
  const ask = document.querySelector(".ask")?.getBoundingClientRect().top;
  const from = (top ?? 0) + 8;
  const to = (ask ?? window.innerHeight) - 8;
  if (word.top >= from && word.bottom <= to) return false;
  // The whole paragraph if the word then fits, or else the word itself.
  const fits = word.bottom - turn.top <= to - from - 16;
  // Jump, so following does not fight a smooth scroll.
  window.scrollBy({
    top: (fits ? turn.top : word.top) - from - 16,
    behavior: "instant",
  });
  return true;
}

export function Transcript({
  session,
  now,
  following,
  onScrollAway,
  onCite,
}: {
  session: Session;
  now: Snapshot;
  following: boolean;
  onScrollAway: () => void;
  onCite: (id: string) => void;
}) {
  const { timeline, heard, playlist } = now;
  const box = useRef<HTMLDivElement>(null);
  const [held, setHeld] = useState<typeof heard | null>(null);
  const shown = held ?? heard;
  const block = blocks(timeline.lines);
  const current = timeline.lines[shown.index]?.key;
  const missing = timeline.lines[shown.index];
  const lostTimes = missing ? timingsMissing(missing) : false;

  // Follow the voice until the listener scrolls (PLY-015).
  useEffect(() => {
    const away = (event?: Event) => {
      // Moving the timeline or the list of ideas is not scrolling the transcript.
      const on = event?.target;
      if (on instanceof Element && on.closest(".transport, .ask, .source"))
        return;
      onScrollAway();
    };
    const keys = (event: globalThis.KeyboardEvent) => {
      if (["PageUp", "PageDown", "Home", "End"].includes(event.key)) away();
    };
    // Reading on with Tab, or dragging the scroll bar.
    let tabbed = false;
    const key = (event: globalThis.KeyboardEvent) =>
      (tabbed = event.key === "Tab");
    const into = (event: FocusEvent) => {
      if (tabbed && box.current?.contains(event.target as Node)) onScrollAway();
    };
    const bar = (event: MouseEvent) => {
      if (event.target === document.documentElement) onScrollAway();
    };
    window.addEventListener("keydown", key, true);
    window.addEventListener("focusin", into);
    window.addEventListener("mousedown", bar);
    window.addEventListener("wheel", away, { passive: true });
    window.addEventListener("touchmove", away, { passive: true });
    window.addEventListener("keydown", keys);
    return () => {
      window.removeEventListener("keydown", key, true);
      window.removeEventListener("focusin", into);
      window.removeEventListener("mousedown", bar);
      window.removeEventListener("wheel", away);
      window.removeEventListener("touchmove", away);
      window.removeEventListener("keydown", keys);
    };
  }, [onScrollAway]);
  // A hidden tab keeps the last painted word, then corrects it on return (ES-01 3.4).
  useEffect(() => {
    const sync = () => setHeld(document.hidden ? heard : null);
    document.addEventListener("visibilitychange", sync);
    return () => document.removeEventListener("visibilitychange", sync);
  }, [heard]);
  useEffect(() => {
    if (following) follow(box.current);
    // Also when other lines are shown around the same word, or something covers it.
  }, [following, current, shown.word, now.notice, now.problem, timeline]);
  // An offer above it, or a letter type that loads late, moves the word without changing it.
  useEffect(() => {
    if (!following || typeof ResizeObserver === "undefined") return;
    const sizes = new ResizeObserver(() => follow(box.current));
    for (const name of [".deck", ".ask", "main"]) {
      const part = document.querySelector(name);
      if (part) sizes.observe(part);
    }
    return () => sizes.disconnect();
  }, [following]);

  const turn = (one: Turn) => {
    const inside = shown.index - one.first;
    const here = inside >= 0 && inside < one.lines.length;
    const line = here ? one.lines[inside] : undefined;
    return (
      <TurnView
        key={`${one.lines[0]?.key}:${one.first}`}
        session={session}
        turn={one}
        at={one.lines[0]?.at ?? 0}
        line={here ? inside : -1}
        word={here ? shown.word : -1}
        whole={!!line && timingsMissing(line)}
        passages={playlist.passages}
        onCite={onCite}
      />
    );
  };

  const opening = (one: Block | undefined) =>
    (one?.kind === "turn" ? one.turn : one?.turns[0])?.lines[0];
  return (
    <div className="transcript" ref={box}>
      {lostTimes && (
        <p className="quiet" role="status">
          Word times are missing for this line. The whole line is marked.
        </p>
      )}
      {block.map((one, n) => {
        const first = opening(one);
        const number = first?.chapter;
        const starts = number !== opening(block[n - 1])?.chapter;
        const title = playlist.chapters.find((c) => c.number === number)?.title;
        return (
          <Fragment key={first?.key}>
            {starts && (
              <h2 className="chapter-title">
                Chapter {number}: {title}
              </h2>
            )}
            {one.kind === "turn" ? (
              turn(one.turn)
            ) : (
              <AnswerView session={session} now={now} id={one.question}>
                {one.turns.map(turn)}
              </AnswerView>
            )}
          </Fragment>
        );
      })}
    </div>
  );
}

function AnswerView({
  session,
  now,
  id,
  children,
}: {
  session: Session;
  now: Snapshot;
  id: string;
  children: React.ReactNode;
}) {
  const { lines } = now.timeline;
  const question = now.playlist.questions.find((q) => q.question_id === id);
  const followups = now.playlist.questions.filter(
    (q) => q.parent_question_id === id && q.state === "inserted",
  );
  const mine = lines.filter((line) => line.question === id);
  const added = mine.reduce((sum, line) => sum + line.end - line.start, 0);
  const start = mine[0]?.at ?? 0;
  return (
    <section className="answer" aria-label={`Your question: ${question?.text}`}>
      <div className="between">
        <Tag tone="green">Your question</Tag>
        <span className="quiet">
          {clock(start)} · added {Math.round(added)} s to your copy
        </span>
      </div>
      <h3>{question?.text}</h3>
      {children}
      {followups.length > 0 && (
        <p className="quiet">
          Follow-up: {followups.map((q) => q.text).join(" · ")}
        </p>
      )}
      <p className="quiet">
        <AnswerLabel
          playlist={now.playlist}
          test={question?.result.test_model}
        />
      </p>
      {question?.result.partly && (
        <p className="quiet">
          <span className="tag amber">Part covered</span>
          {question.result.missing &&
            ` Not in the documents: ${question.result.missing}`}
        </p>
      )}
      <div className="row">
        <Button
          onClick={() => {
            session.seek(start + 0.01);
            session.play();
          }}
        >
          Play answer again
        </Button>
        <Button onClick={() => void session.remove(id)}>
          Remove from my copy
        </Button>
      </div>
    </section>
  );
}

type TurnProps = {
  session: Session;
  turn: Turn;
  at: number;
  /** Which of its sentences and words is being spoken, or -1. */
  line: number;
  word: number;
  /** Highlight every word of the current line when its timings are missing. */
  whole: boolean;
  passages: Record<string, Passage>;
  onCite: (id: string) => void;
};

const TurnView = memo(
  function TurnView(props: TurnProps) {
    const { session, turn, at, passages, onCite } = props;
    const now = props.line >= 0;
    const speaker = turn.lines[0]?.speaker ?? "";

    // One tab stop for a line. Arrow keys move by word, and Enter plays (ES-01 section 8).
    const move = (event: KeyboardEvent<HTMLElement>) => {
      const words = [
        ...event.currentTarget.querySelectorAll<HTMLElement>(".w"),
      ];
      const on = words.indexOf(event.target as HTMLElement);
      const step = { ArrowRight: 1, ArrowLeft: -1 }[event.key];
      if (on < 0) return;
      if (step) words[on + step]?.focus();
      else if (["Enter", " "].includes(event.key)) words[on]?.click();
      else return;
      event.preventDefault();
    };

    return (
      <div className={now ? "turn now" : "turn"}>
        <div className="who">
          <b>{SPEAKERS[speaker] ?? speaker}</b>
          {clock(at)}
        </div>
        <p className="said" data-keys onKeyDown={move}>
          {turn.lines.map((line, n) => {
            const cites = line.citations.filter((id) => passages[id]);
            return (
              <Fragment key={line.key}>
                {line.words.map((word, w) => (
                  <Fragment key={w}>
                    <span
                      className={
                        n === props.line && (props.whole || w === props.word)
                          ? "w on"
                          : "w"
                      }
                      role="button"
                      tabIndex={n === 0 && w === 0 ? 0 : -1}
                      onClick={() => {
                        session.goToWord(turn.first + n, w);
                        session.play();
                      }}
                    >
                      {word}
                    </span>{" "}
                  </Fragment>
                ))}
                {onePerPage(cites, passages).map((id) => (
                  <Fragment key={id}>
                    <button
                      type="button"
                      className="cite"
                      onClick={() => onCite(id)}
                    >
                      {passages[id]?.page
                        ? `${passages[id].mark ? "Page" : "Slide"} ${passages[id].page}`
                        : "Source"}
                    </button>{" "}
                  </Fragment>
                ))}
              </Fragment>
            );
          })}
        </p>
      </div>
    );
  },
  (a, b) =>
    a.line === b.line &&
    a.word === b.word &&
    a.whole === b.whole &&
    a.at === b.at &&
    a.turn.first === b.turn.first &&
    a.turn.lines.length === b.turn.lines.length &&
    a.turn.lines[0]?.key === b.turn.lines[0]?.key,
);
