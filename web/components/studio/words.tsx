"use client";

import { useEffect, useRef, useState } from "react";

import { studio } from "@/lib/studio";
import { Alert, useAct, useSound } from "./parts";

/** Words that the voices do not know. Nobody guesses how to say them (ES-06 section 7). */
export function Words({
  words,
  voice,
  onSaved,
}: {
  words: string[];
  voice: string;
  onSaved: () => unknown;
}) {
  return (
    <section className="alert stack" aria-label="Words to pronounce">
      <h2>
        {words.length === 1
          ? "1 word needs a pronunciation"
          : `${words.length} words need a pronunciation`}
      </h2>
      <p>
        Write each one as it sounds, such as “O I D C”. The words on screen do
        not change.
      </p>
      {words.map((word) => (
        <Word key={word} word={word} voice={voice} onSaved={onSaved} />
      ))}
    </section>
  );
}

function Word({
  word,
  voice,
  onSaved,
}: {
  word: string;
  voice: string;
  onSaved: () => unknown;
}) {
  const [say, setSay] = useState("");
  const [refused, setRefused] = useState(false);
  const { busy, problem, act } = useAct();
  const { heard, toggle } = useSound();
  const gone = useRef(false);
  useEffect(() => {
    gone.current = false;
    return () => void (gone.current = true);
  }, []);
  const listen = () =>
    act(async () => {
      setRefused(false);
      // A worker makes it, which takes a moment.
      for (let tries = 0; tries < 60 && !gone.current; tries++) {
        const { state, url } = await studio.hearWord(word, say.trim(), voice);
        if (url) return toggle(word, url);
        if (state === "refused") return setRefused(true);
        await new Promise((resolve) => setTimeout(resolve, 500));
      }
      setRefused(true);
    });
  return (
    <form
      className="stack tight"
      onSubmit={(event) => {
        event.preventDefault();
        void act(async () => {
          await studio.pronounce(word, say.trim());
          await onSaved();
        });
      }}
    >
      <label>
        <b>{word}</b>: say it as
        <input
          className="field"
          value={say}
          maxLength={200}
          onChange={(event) => setSay(event.target.value)}
        />
      </label>
      {refused && (
        <p className="wrong" role="alert">
          The voice cannot say that. Write it another way.
        </p>
      )}
      <Alert>{problem}</Alert>
      <div className="row">
        <button
          type="button"
          className="button"
          disabled={busy || !say.trim()}
          onClick={() => void listen()}
        >
          {heard === word ? "Stop" : "Listen"}
        </button>
        <button className="primary" disabled={busy || !say.trim()}>
          Save
        </button>
      </div>
    </form>
  );
}
