"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import type { Session, Snapshot, Speech } from "@/lib/session";
import {
  linesReady,
  offeredVoices,
  saveVoices,
  type Voice,
} from "@/lib/voices";
import { SPEAKERS } from "./transcript";

// The address of a preview works for 15 minutes.
const FRESH_MS = 10 * 60_000;
const FIRST_LOOK_MS = 2000;
/** With no new line for this long, it stops looking and says so. */
const STUCK_MS = 180_000;
const LONGEST_LOOK_MS = 30_000;

/** Plays one preview at a time. The podcast pauses for it and goes on after it. */
function usePreview(session: Session, playing: boolean) {
  const [heard, setHeard] = useState<string | null>(null);
  const current = useRef<{ speech: Speech; goOn: boolean } | null>(null);

  const stop = useCallback(
    (goOn: boolean) => {
      const was = current.current;
      if (!was) return;
      current.current = null;
      setHeard(null);
      was.speech.stop();
      if (goOn && was.goOn) session.play();
    },
    [session],
  );
  // The listener pressed Play, or an answer has started.
  useEffect(() => {
    if (playing) stop(false);
  }, [playing, stop]);
  useEffect(() => () => stop(true), [stop]);

  const toggle = (voice: Voice, host: string) => {
    const key = `${host} ${voice.id}`;
    if (heard === key) return stop(true);
    const goOn = current.current?.goOn ?? session.read().playing;
    stop(false);
    if (goOn) session.pause();
    const { rate } = session.read();
    const speech = session.say([voice.preview], rate, () => stop(true));
    current.current = { speech, goOn };
    setHeard(key);
  };
  return { heard, toggle };
}

export function VoicesPanel({
  session,
  now,
  onClose,
}: {
  session: Session;
  now: Snapshot;
  onClose: () => void;
}) {
  const [offered, setOffered] = useState<Voice[] | null>(null);
  const [chosen, setChosen] = useState(now.playlist.voices);
  const [problem, setProblem] = useState("");
  const [saving, setSaving] = useState(false);
  const { heard, toggle } = usePreview(session, now.playing);
  const title = useRef<HTMLHeadingElement>(null);

  useEffect(() => {
    title.current?.focus({ preventScroll: true });
    const load = () =>
      offeredVoices().then(setOffered, () =>
        setProblem("The voices could not load. Close this and try again."),
      );
    void load();
    const timer = setInterval(load, FRESH_MS);
    return () => clearInterval(timer);
  }, []);

  const speakers = Object.keys(chosen).sort();
  const shared = new Set(Object.values(chosen)).size < speakers.length;
  const save = async () => {
    const { voices } = now.playlist;
    const { ready, total } = linesReady(now.playlist);
    // The same voices again is a new try, if some lines could not be made.
    if (ready === total && speakers.every((one) => chosen[one] === voices[one]))
      return onClose();
    setSaving(true);
    try {
      await saveVoices(session, chosen);
      onClose();
    } catch {
      setSaving(false);
      setProblem("Your choice was not saved. Try again.");
    }
  };

  return (
    // "source" gives it the same place as the source panel.
    <section
      className="card source voices"
      aria-label="Voices"
      data-keys
      onKeyDown={(event) => {
        if (event.key !== "Escape") return;
        // Not also what is under it.
        event.stopPropagation();
        onClose();
      }}
    >
      <div className="between">
        <h2 ref={title} tabIndex={-1}>
          Voices
        </h2>
        <button type="button" className="plain" onClick={onClose}>
          Close
        </button>
      </div>
      <p className="quiet">
        Pick a voice for each host. The change starts at the next line that is
        ready. You keep your place, and nothing said changes.
      </p>
      {!offered && !problem && <p role="status">Loading the voices</p>}
      {offered?.length === 0 && (
        <p role="status">The voices are being prepared. Try again later.</p>
      )}
      {!!offered?.length &&
        speakers.map((speaker) => {
          const host = SPEAKERS[speaker] ?? speaker;
          // A copy keeps its voice, even if that is no longer offered.
          const kept = now.playlist.voices[speaker];
          const choices = offered.some((voice) => voice.id === kept)
            ? offered
            : [...offered, { id: kept ?? "", label: "The voice in use now" }];
          const pick = (voice: string) =>
            setChosen({ ...chosen, [speaker]: voice });
          const preview = (voice: Voice | undefined, word: string) => {
            const label = heard === `${host} ${voice?.id}` ? "Stop" : word;
            return (
              <button
                type="button"
                className="button"
                disabled={!voice}
                aria-label={`${label} ${voice?.label}, ${host}`}
                onClick={() => voice && toggle(voice, host)}
              >
                {label}
              </button>
            );
          };
          return (
            <fieldset key={speaker}>
              <legend>{host}</legend>
              <div className="pick">
                <select
                  className="field"
                  aria-label={`${host} voice`}
                  value={chosen[speaker]}
                  onChange={(event) => pick(event.target.value)}
                >
                  {choices.map((voice) => (
                    <option key={voice.id} value={voice.id}>
                      {voice.label}
                    </option>
                  ))}
                </select>
                {preview(
                  offered.find((voice) => voice.id === chosen[speaker]),
                  "Preview",
                )}
              </div>
              {/* A phone shows every voice instead of a menu. */}
              {choices.map((voice) => (
                <div className="option" key={voice.id}>
                  <label>
                    <input
                      type="radio"
                      name={speaker}
                      checked={chosen[speaker] === voice.id}
                      onChange={() => pick(voice.id)}
                    />
                    {voice.label}
                  </label>
                  {"preview" in voice && preview(voice, "Play")}
                </div>
              ))}
            </fieldset>
          );
        })}
      <div role="alert">
        {shared && (
          <p className="warning">Both hosts cannot use the same voice.</p>
        )}
        {problem && <p className="warning">{problem}</p>}
      </div>
      <button
        type="button"
        className="primary"
        disabled={!offered?.length || shared || saving}
        onClick={() => void save()}
      >
        Done
      </button>
    </section>
  );
}

/** Shown until every line is in the chosen voices. It looks for new audio meanwhile. */
export function VoicesProgress({
  session,
  now,
}: {
  session: Session;
  now: Snapshot;
}) {
  const { ready, total } = linesReady(now.playlist);
  const done = ready === total;
  const [stuck, setStuck] = useState(-1);

  // Starts again with each line that is ready, and looks less often if there is none.
  useEffect(() => {
    if (done) return;
    let timer = 0;
    let gone = false;
    let waited = 0;
    const look = (wait: number) => {
      timer = window.setTimeout(async () => {
        await session.refresh().catch(() => {});
        waited += wait;
        if (waited > STUCK_MS && !gone) return setStuck(ready);
        if (!gone) look(Math.min(wait * 2, LONGEST_LOOK_MS));
      }, wait);
    };
    look(FIRST_LOOK_MS);
    return () => {
      gone = true;
      clearTimeout(timer);
    };
  }, [session, ready, done]);

  if (done) return null;
  if (stuck === ready)
    return (
      <p className="quiet new-voices" role="status">
        {total - ready} of {total} lines are not in the new voice yet. They play
        in the old one. To try again, open Voices and press Done.
      </p>
    );
  return (
    <div className="new-voices">
      <p className="quiet">
        New voices: {ready} of {total} lines ready
      </p>
      <div
        className="meter"
        role="progressbar"
        aria-label="Lines ready in the new voices"
        aria-valuemin={0}
        aria-valuemax={total}
        aria-valuenow={ready}
      >
        <i style={{ width: `${(ready / total) * 100}%` }} />
      </div>
    </div>
  );
}
