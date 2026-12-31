"use client";

import type { Session, Snapshot } from "@/lib/session";
import { clock } from "@/lib/timeline";
import type { Playlist } from "@/lib/types";

const SPEEDS = [1, 1.25, 1.5, 2, 0.75];

const inWords = (seconds: number) => {
  const whole = Math.round(seconds);
  return `${Math.floor(whole / 60)} minutes ${whole % 60} seconds`;
};

/** Where each question's answer is in the listener's copy. */
export function askedRanges(now: Snapshot) {
  const { lines } = now.timeline;
  const inside = now.playlist.questions.filter((q) => q.state === "inserted");
  return inside.flatMap((question: Playlist["questions"][number]) => {
    const mine = lines.filter((l) => l.question === question.question_id);
    const [first] = mine;
    const last = mine.at(-1);
    if (!first || !last) return [];
    const end = last.at + last.end - last.start;
    return [{ question, chapter: first.chapter, at: first.at, end }];
  });
}

export function Transport({
  session,
  now,
}: {
  session: Session;
  now: Snapshot;
}) {
  const { timeline, heard, playing, rate } = now;
  const time = session.time();
  const number = timeline.lines[heard.index]?.chapter;
  const chapter = timeline.chapters.find((c) => c.number === number);
  if (!chapter) return null;
  const length = Math.max(1, chapter.length);
  const share = (at: number) =>
    `${(Math.min(Math.max(0, at - chapter.at), length) / length) * 100}%`;
  const ranges = askedRanges(now).filter((r) => r.chapter === number);
  const next = SPEEDS[(SPEEDS.indexOf(rate) + 1) % SPEEDS.length] ?? 1;

  return (
    <section className="transport" aria-label="Player">
      <div className="between head">
        <b>
          Chapter {chapter.number} of {timeline.chapters.length}:{" "}
          {chapter.title}
        </b>
        <span className="quiet">{clock(chapter.length)}</span>
      </div>
      <div className="slider" data-keys>
        <div className="rail" />
        <div className="played" style={{ width: share(time) }} />
        {ranges.map((range) => (
          <div
            key={range.question.question_id}
            className="asked"
            style={{
              left: share(range.at),
              width: `${((range.end - range.at) / length) * 100}%`,
            }}
          />
        ))}
        <div className="knob" style={{ left: share(time) }} />
        <input
          type="range"
          aria-label="Place in this chapter"
          aria-valuetext={`${inWords(time)} of ${inWords(timeline.total)}, chapter ${chapter.number}, ${chapter.title}`}
          min={0}
          max={length}
          step={1}
          value={Math.min(time - chapter.at, length)}
          onChange={(event) =>
            session.seek(chapter.at + Number(event.target.value))
          }
        />
      </div>
      {ranges.length > 0 && (
        <div className="marks">
          {ranges.map((range) => (
            <button
              key={range.question.question_id}
              type="button"
              onClick={() => session.seek(range.at + 0.01)}
            >
              <span className="sr">Your question at </span>
              {clock(range.at)} {range.question.text}
            </button>
          ))}
        </div>
      )}
      <div className="controls">
        <span className="now">{clock(time)}</span>
        <div className="middle">
          <button
            type="button"
            className="plain"
            onClick={() => session.skip(-15)}
          >
            Back 15<span className="label"> s</span>
          </button>
          <button
            type="button"
            className="big"
            aria-label={playing ? "Pause" : "Play"}
            onClick={() => session.toggle()}
          >
            <svg
              width="20"
              height="20"
              viewBox="0 0 18 18"
              fill="#fff"
              aria-hidden
            >
              {playing ? (
                <path d="M3 2h4v14H3zM11 2h4v14h-4z" />
              ) : (
                <path d="M4 1.5v15l12-7.5z" />
              )}
            </svg>
          </button>
          <button
            type="button"
            className="plain"
            onClick={() => session.skip(15)}
          >
            Forward 15<span className="label"> s</span>
          </button>
        </div>
        <div className="right">
          <button
            type="button"
            className="speed"
            aria-label={`Speed ${rate}x. Change to ${next}x`}
            onClick={() => session.setRate(next)}
          >
            <span className="label">Speed </span>
            {rate}x
          </button>
          <span>
            {clock(Math.round(timeline.original) + Math.round(timeline.added))}{" "}
            {timeline.added >= 0.5 && (
              <span className="added">
                ({clock(timeline.original)} + {clock(timeline.added)})
              </span>
            )}
          </span>
        </div>
      </div>
      <div className="parts" role="group" aria-label="Chapters">
        {timeline.chapters.map((part) => {
          const done = Math.min(Math.max(0, time - part.at), part.length);
          return (
            <button
              key={part.number}
              type="button"
              aria-current={part.number === number ? "true" : undefined}
              onClick={() => session.seek(part.at)}
            >
              <i>
                <i style={{ width: `${(done / (part.length || 1)) * 100}%` }} />
              </i>
              <span>
                {part.number} {part.title}
              </span>
            </button>
          );
        })}
      </div>
    </section>
  );
}
