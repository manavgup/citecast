"use client";

import Link from "next/link";
import { useState } from "react";

import {
  minutes,
  plural,
  studio,
  type Claim,
  type Conflict,
  type Making,
} from "@/lib/studio";
import { Alert, Marked, place, useAct } from "./parts";
import { Notes } from "./making";

const day = (at: string) =>
  new Date(at).toLocaleDateString("en-GB", { day: "numeric", month: "long" });

/** The plan, before anything is written. A person changes it and approves it (ES-07 section 6). */
export function OutlineReview({
  now,
  onChange,
}: {
  now: Making;
  onChange: () => Promise<void>;
}) {
  const id = now.episode_version_id;
  const outline = now.outline!;
  const { busy, problem, act } = useAct(onChange);
  const as = (all: { number: number; title: string }[]) =>
    JSON.stringify(all.map((one) => [one.number, one.title.trim()]));
  const [typed, setTitle] = useState<string | null>(null);
  const title = typed ?? now.title;
  // What was changed here stays when a disagreement is settled. It belongs to one set of chapters,
  // so a new plan drops it.
  const base = as(outline.chapters);
  const [draft, setDraft] = useState({ base: "", list: outline.chapters });
  const chapters =
    draft.base === base
      ? draft.list.map(({ number, title }) => ({
          ...outline.chapters.find((one) => one.number === number)!,
          title,
        }))
      : outline.chapters;
  const setChapters = (list: typeof chapters) => setDraft({ base, list });
  const [renaming, setRenaming] = useState<number | null>(null);
  const [note, setNote] = useState("");
  const changed = title.trim() !== now.title || as(chapters) !== base;
  const valid = title.trim() && chapters.every((one) => one.title.trim());
  const open = outline.conflicts.filter((one) => one.must_keep && !one.settled);
  const lowered = outline.notes.some((one) => one.code === "lowered");
  const undo = () => {
    setTitle(null);
    setDraft({ base: "", list: outline.chapters });
    setRenaming(null);
  };
  const move = (from: number, by: number) => {
    const next = [...chapters];
    const [one] = next.splice(from, 1);
    next.splice(from + by, 0, one!);
    setChapters(next);
  };

  return (
    <div className="stack">
      <section className="card stack tight">
        <h2>
          {open.length
            ? "Your outline is almost ready"
            : "Your outline is ready"}
        </h2>
        <p>
          About {minutes(Math.max(1, Math.round(outline.minutes)))},{" "}
          {plural(outline.chapters.length, "chapter")}
          {outline.parts.length > 1 &&
            `, in a series of ${outline.parts.length} episodes`}
          . Nothing is written until you approve it.
        </p>
        <Notes now={now} />
        {lowered && (
          <div className="row">
            <Link className="button" href="/studio">
              Add documents
            </Link>
          </div>
        )}
      </section>
      {outline.conflicts.map((one) => (
        <ConflictCard
          key={one.id}
          conflict={one}
          busy={busy}
          onSettle={(side) => void act(() => studio.settle(one.id, side))}
        />
      ))}
      <label className="stack tight">
        <b>Title</b>
        <input
          className="field"
          value={title}
          maxLength={200}
          disabled={!now.mine}
          onChange={(event) => setTitle(event.target.value)}
        />
      </label>
      <ol className="outline">
        {chapters.map((one, place) => (
          <li className="card stack tight" key={one.number}>
            {renaming === one.number ? (
              <form
                className="row"
                onSubmit={(event) => {
                  event.preventDefault();
                  setRenaming(null);
                }}
              >
                <input
                  className="field grow"
                  aria-label={`Title of chapter ${place + 1}`}
                  autoFocus
                  maxLength={200}
                  value={one.title}
                  onChange={(event) =>
                    setChapters(
                      chapters.map((other) =>
                        other === one
                          ? { ...one, title: event.target.value }
                          : other,
                      ),
                    )
                  }
                />
                <button className="button">Done</button>
              </form>
            ) : (
              <div className="between">
                <h2>
                  {place + 1}. {one.title}
                </h2>
                <span className="tag">
                  {one.minutes < 1
                    ? "Under a minute"
                    : minutes(Math.round(one.minutes))}
                </span>
              </div>
            )}
            {one.serves_goal && (
              <p>
                <span className="quiet">How it serves your goal: </span>
                {one.serves_goal}
              </p>
            )}
            <details>
              <summary>{plural(one.claims.length, "point")}</summary>
              <ul className="points">
                {one.claims.map((claim) => (
                  <Point key={claim.id} claim={claim} />
                ))}
              </ul>
            </details>
            {now.mine && (
              <div className="row">
                <button
                  type="button"
                  className="button"
                  aria-label={`Rename chapter ${place + 1}`}
                  onClick={() => setRenaming(one.number)}
                >
                  Rename
                </button>
                <button
                  type="button"
                  className="button"
                  aria-label={`Move chapter ${place + 1} up`}
                  disabled={place === 0}
                  onClick={() => move(place, -1)}
                >
                  Move up
                </button>
                <button
                  type="button"
                  className="button"
                  aria-label={`Move chapter ${place + 1} down`}
                  disabled={place === chapters.length - 1}
                  onClick={() => move(place, 1)}
                >
                  Move down
                </button>
                <button
                  type="button"
                  className="button"
                  aria-label={`Remove chapter ${place + 1}`}
                  disabled={chapters.length < 2}
                  onClick={() =>
                    setChapters(chapters.filter((other) => other !== one))
                  }
                >
                  Remove
                </button>
              </div>
            )}
          </li>
        ))}
      </ol>
      {chapters.length < outline.chapters.length && (
        <p className="quiet">
          Rules of a removed chapter that must stay move to the chapter beside
          it.
        </p>
      )}
      {outline.not_supported.length > 0 && (
        <section className="card stack tight">
          <h2>What the documents cannot support</h2>
          <ul>
            {outline.not_supported.map((text) => (
              <li key={text}>{text}</li>
            ))}
          </ul>
        </section>
      )}
      <Coverage rows={outline.coverage} />
      {now.mine && (
        <details className="card">
          <summary>Plan again</summary>
          <div className="stack">
            <label className="stack tight">
              What should be different?
              <textarea
                className="field"
                rows={2}
                maxLength={1000}
                value={note}
                onChange={(event) => setNote(event.target.value)}
              />
            </label>
            <div className="row">
              <button
                type="button"
                className="button"
                disabled={busy}
                onClick={() =>
                  void act(() => studio.planAgain(id, note.trim()))
                }
              >
                Make a new outline
              </button>
              <button
                type="button"
                className="button"
                disabled={busy}
                onClick={() => void act(() => studio.stop(id))}
              >
                Stop
              </button>
            </div>
          </div>
        </details>
      )}
      <Alert>{problem}</Alert>
      <div className="actions">
        {changed ? (
          <>
            <button type="button" className="button" onClick={undo}>
              Undo
            </button>
            <button
              type="button"
              className="primary"
              disabled={busy || !valid}
              onClick={() =>
                void act(() =>
                  studio.changeOutline(
                    id,
                    title.trim(),
                    chapters.map((one) => ({
                      number: one.number,
                      title: one.title.trim(),
                    })),
                  ),
                )
              }
            >
              Save changes
            </button>
          </>
        ) : (
          <>
            <button
              type="button"
              className="primary"
              disabled={busy || open.length > 0}
              onClick={() =>
                void act(() =>
                  studio.approve(id, "outline", now.hashes.outline!),
                )
              }
            >
              Approve and write the script
            </button>
            {open.length > 0 && (
              <p className="quiet">Settle the disagreement at the top first.</p>
            )}
          </>
        )}
      </div>
    </div>
  );
}

function Point({ claim }: { claim: Claim }) {
  return (
    <li>
      {claim.must_keep && <span className="tag amber">Must stay</span>}{" "}
      {claim.statement}
      <span className="quiet">
        {" "}
        {place({
          source: claim.document,
          page: claim.page,
          heading: claim.heading ?? "",
        })}
      </span>
    </li>
  );
}

function Coverage({
  rows,
}: {
  rows: NonNullable<Making["outline"]>["coverage"];
}) {
  const names = [...new Set(rows.map((row) => row.document))];
  return (
    <details className="card">
      <summary>What is used from each document</summary>
      {names.map((name) => (
        <div key={name} className="stack tight coverage">
          <h3>{name}</h3>
          {rows
            .filter((row) => row.document === name)
            .map((row) => (
              <div key={row.heading ?? ""}>
                <p>
                  {row.heading ?? "Without a heading"}:{" "}
                  <b>
                    {row.used} of {plural(row.found, "point")} used
                  </b>
                </p>
                {row.left_out.length > 0 && (
                  <details>
                    <summary>
                      {plural(row.left_out.length, "point")} not used
                    </summary>
                    <ul className="points">
                      {row.left_out.map((text) => (
                        <li key={text}>{text}</li>
                      ))}
                    </ul>
                  </details>
                )}
              </div>
            ))}
        </div>
      ))}
    </details>
  );
}

function ConflictCard({
  conflict: one,
  busy,
  onSettle,
}: {
  conflict: Conflict;
  busy: boolean;
  onSettle: (side: "a" | "b" | "both") => void;
}) {
  const side = (name: "a" | "b") => (
    <div className="card stack tight">
      <p className="quiet">{place(one[name].passage)}</p>
      <blockquote>
        <Marked text={one[name].passage.text} mark={one[name].passage.mark} />
      </blockquote>
      <button
        type="button"
        className="button"
        disabled={busy}
        aria-pressed={one.settled === name}
        aria-label={`Use this one, from ${one[name].document}`}
        onClick={() => onSettle(name)}
      >
        {one.settled === name ? "This one is used" : "Use this one"}
      </button>
    </div>
  );
  return (
    <section
      className={one.settled ? "card stack" : "alert stack"}
      aria-label="Two documents disagree"
    >
      <h2>Two documents disagree{one.must_keep ? " on a rule" : ""}</h2>
      {one.about && <p>{one.about}</p>}
      <div className="sides">
        {side("a")}
        {side("b")}
      </div>
      <div className="row">
        <button
          type="button"
          className="button"
          disabled={busy}
          aria-pressed={one.settled === "both"}
          onClick={() => onSettle("both")}
        >
          Say both
        </button>
        {one.settled && (
          <p className="quiet">
            {one.settled_by
              ? `Settled by ${one.settled_by}, ${day(one.settled_at!)}.`
              : "Settled by the document that you chose to follow."}{" "}
            You can change it until you approve the outline.
          </p>
        )}
        {!one.settled && !one.must_keep && (
          <p className="quiet">
            Without a choice, the hosts say both and name each document.
          </p>
        )}
      </div>
    </section>
  );
}
