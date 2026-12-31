"use client";

import type { Session, Snapshot } from "@/lib/session";
import { clock, shownLength } from "@/lib/timeline";
import type { Playlist } from "@/lib/types";

import { nextSpeed } from "./player-keys";
import { Button, IconButton } from "./ui";

export const inWords = (seconds: number) => {
  const whole = Math.round(seconds);
  return `${Math.floor(whole / 60)} minutes ${whole % 60} seconds`;
};

export const questionName = (at: number, text: string) =>
  `Your question at ${inWords(at)}, ${text}`;

/** Where each question's answer is in the listener's copy. */
export function askedRanges(now: Snapshot) {
  const { lines } = now.timeline;
  const inside = now.playlist.questions.filter((q) => q.state === "inserted");
  const ranges = inside.flatMap((question: Playlist["questions"][number]) => {
    const mine = lines.filter((l) => l.question === question.question_id);
    const [first] = mine;
    const last = mine.at(-1);
    if (!first || !last) return [];
    const end = last.at + last.end - last.start;
    return [{ question, chapter: first.chapter, at: first.at, end }];
  });
  return ranges.toSorted((a, b) => a.at - b.at);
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
  const total = Math.max(1, timeline.total);
  const share = (at: number) =>
    `${(Math.min(Math.max(0, at - chapter.at), length) / length) * 100}%`;
  const across = (at: number) =>
    `${(Math.min(Math.max(0, at), total) / total) * 100}%`;
  const ranges = askedRanges(now);
  const inChapter = ranges.filter((r) => r.chapter === number);
  const next = nextSpeed(rate);
  const added = timeline.added >= 0.5;

  return (
    <section className="transport" aria-label="Player">
      <div className="between head">
        <b>
          Chapter {chapter.number} of {timeline.chapters.length}:{" "}
          {chapter.title}
        </b>
        <span className="quiet">{clock(chapter.length)}</span>
      </div>
      <div className="slider" data-keys data-scale="chapter">
        <div className="rail" />
        <div className="played" style={{ width: share(time) }} />
        {inChapter.map((range) => (
          <div
            key={range.question.question_id}
            className="asked"
            data-question={range.question.question_id}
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
            <Button
              key={range.question.question_id}
              aria-label={questionName(range.at, range.question.text)}
              onClick={() => session.seek(range.at + 0.01)}
            >
              {clock(range.at)} {range.question.text}
            </Button>
          ))}
        </div>
      )}
      <div className="controls">
        <span className="now" aria-label={`Elapsed ${inWords(time)}`}>
          {clock(time)}
        </span>
        <div className="middle">
          <Button variant="plain" onClick={() => session.skip(-15)}>
            Back 15<span className="label"> s</span>
          </Button>
          <IconButton
            label={playing ? "Pause" : "Play"}
            onClick={() => session.toggle()}
          >
            {playing ? <PauseMark /> : <PlayMark />}
          </IconButton>
          <Button variant="plain" onClick={() => session.skip(15)}>
            Forward 15<span className="label"> s</span>
          </Button>
        </div>
        <div className="right">
          <Button
            className="speed"
            aria-label={`Speed ${rate}x. Change to ${next}x`}
            onClick={() => session.setRate(next)}
          >
            <span className="label">Speed </span>
            {rate}x
          </Button>
          <span
            aria-label={`Length ${shownLength(timeline.original, timeline.added)}`}
          >
            {added ? (
              <>
                {clock(
                  Math.round(timeline.original) + Math.round(timeline.added),
                )}{" "}
                <span className="added">
                  ({clock(timeline.original)} + {clock(timeline.added)})
                </span>
              </>
            ) : (
              shownLength(timeline.original, timeline.added)
            )}
          </span>
        </div>
      </div>
      <div
        className="whole-episode"
        role="group"
        aria-label="Whole episode"
        data-scale="episode"
      >
        <div className="whole-episode-track">
          <div className="rail" />
          <div className="played" style={{ width: across(time) }} />
          {timeline.chapters.map((part) => (
            <i
              key={part.number}
              className="chapter-edge"
              style={{ left: across(part.at) }}
            />
          ))}
          {ranges.map((range) => (
            <div
              key={range.question.question_id}
              className="asked"
              data-question={range.question.question_id}
              style={{
                left: across(range.at),
                width: `${((range.end - range.at) / total) * 100}%`,
              }}
            />
          ))}
          <div className="knob" style={{ left: across(time) }} />
        </div>
        <div className="parts" role="group" aria-label="Chapters">
          {timeline.chapters.map((part) => {
            const done = Math.min(Math.max(0, time - part.at), part.length);
            return (
              <button
                key={part.number}
                type="button"
                aria-current={part.number === number ? "true" : undefined}
                style={{ flex: `${Math.max(part.length, 1)} 1 0` }}
                aria-label={`Chapter ${part.number}: ${part.title}`}
                onClick={() => session.seek(part.at)}
              >
                <i>
                  <i
                    style={{ width: `${(done / (part.length || 1)) * 100}%` }}
                  />
                </i>
                <span>
                  {part.number} {part.title}
                </span>
              </button>
            );
          })}
        </div>
      </div>
    </section>
  );
}

function PlayMark() {
  return (
    <svg width="20" height="20" viewBox="0 0 18 18" fill="#fff" aria-hidden>
      <path d="M4 1.5v15l12-7.5z" />
    </svg>
  );
}

function PauseMark() {
  return (
    <svg width="20" height="20" viewBox="0 0 18 18" fill="#fff" aria-hidden>
      <path d="M3 2h4v14H3zM11 2h4v14h-4z" />
    </svg>
  );
}
