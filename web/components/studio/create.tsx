"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";

import { ApiError } from "@/lib/api";
import {
  minutes,
  plural,
  studio,
  type Choices,
  type Limits,
  type StudioDocument,
} from "@/lib/studio";
import { offeredVoices, type Voice } from "@/lib/voices";
import {
  Alert,
  LoadProblem,
  ModelNote,
  useAct,
  useLoaded,
  useSound,
} from "./parts";

const HOSTS: Record<string, string> = { host_a: "Host A", host_b: "Host B" };
const PART_MINUTES = 60;

export function Create() {
  const found = useLoaded(() =>
    Promise.all([
      studio.collection(),
      studio.choices(),
      offeredVoices().catch(() => []),
    ]),
  );
  if (!found.value)
    return found.error ? (
      <LoadProblem
        what="Your documents could not load."
        error={found.error}
        onAgain={found.reload}
      />
    ) : (
      <p role="status">Loading</p>
    );
  const [collection, choices, voices] = found.value;
  return (
    <Steps
      collection={collection.id}
      documents={collection.documents}
      choices={choices}
      previews={voices}
    />
  );
}

/** Two steps in one place, so that going back keeps every choice. */
function Steps({
  collection,
  documents,
  choices,
  previews,
}: {
  collection: string;
  documents: StudioDocument[];
  choices: Choices;
  previews: Voice[];
}) {
  const router = useRouter();
  const [step, setStep] = useState<1 | 2>(1);
  const [chosen, setChosen] = useState(() =>
    documents.filter((one) => one.usable).map((one) => one.version_id),
  );
  const [goal, setGoal] = useState("");
  const [missing, setMissing] = useState("");
  const [persona, setPersona] = useState(choices.personas[0]?.id ?? "");
  const [template, setTemplate] = useState(choices.formats[0]?.id ?? "");
  const [tone, setTone] = useState(choices.tones[0]?.id ?? "");
  const [request, setRequest] = useState("");
  const [voices, setVoices] = useState(choices.default_voices);
  const [wins, setWins] = useState("");
  const [limits, setLimits] = useState<Limits | null>(null);
  const [length, setLength] = useState<number | null>(null);
  const [poor, setPoor] = useState(false);
  const field = useRef<HTMLTextAreaElement>(null);
  const title = useRef<HTMLHeadingElement>(null);
  const { busy, problem, act } = useAct();
  // The next page takes a moment to open. Another press would make another podcast.
  const [planned, setPlanned] = useState(false);
  const { heard, toggle } = useSound();
  useEffect(() => {
    title.current?.focus({ preventScroll: true });
    window.scrollTo({ top: 0, behavior: "instant" });
  }, [step]);

  const next = () => {
    if (goal.trim().length < 10) {
      setMissing(
        goal.trim()
          ? "Say a little more, in at least 10 letters."
          : "Write a goal first. It decides what the podcast covers.",
      );
      field.current?.focus();
      return;
    }
    setMissing("");
    void act(async () => {
      setPoor(false);
      try {
        const found = await studio.lengths(collection, chosen, persona);
        setLimits(found);
        setLength((was) =>
          was === null
            ? Math.max(found.shortest, found.standard)
            : Math.min(found.maximum, Math.max(found.shortest, was)),
        );
      } catch (error) {
        if (!(error instanceof ApiError && error.code === "too_little_text"))
          throw error;
        setLimits(null);
        setPoor(true);
      }
      setStep(2);
    });
  };
  const shared = new Set(Object.values(voices)).size < 2;
  // The reason is shown in place of the length.
  const fits = !!limits && limits.shortest <= limits.maximum;
  const plan = () =>
    act(async () => {
      try {
        const made = await studio.create({
          collection_id: collection,
          documents: chosen,
          takes_precedence: wins && chosen.includes(wins) ? [wins] : [],
          goal: goal.trim(),
          persona,
          template,
          tone,
          request: request.trim(),
          voices,
          minutes: length ?? 1,
        });
        setPlanned(true);
        router.push(`/studio/${made}`);
      } catch (error) {
        // The claims were read meanwhile, so the real maximum is known now.
        if (error instanceof ApiError && error.code === "too_long")
          setLimits(await studio.lengths(collection, chosen, persona));
        throw error;
      }
    });

  const cards = (
    legend: string,
    name: string,
    options: Choices["personas"],
    value: string,
    set: (id: string) => void,
  ) => (
    <fieldset className="choices">
      <legend>{legend}</legend>
      {options.map((one) => (
        <label key={one.id} className="choice">
          <input
            type="radio"
            name={name}
            checked={value === one.id}
            onChange={() => set(one.id)}
          />
          <span>
            <b>{one.label}</b>
            {one.about && <span className="quiet">{one.about}</span>}
          </span>
        </label>
      ))}
    </fieldset>
  );

  if (step === 1)
    return (
      <div className="flow">
        <p className="quiet">New podcast · Step 1 of 2</p>
        <h1 ref={title} tabIndex={-1}>
          Documents and goal
        </h1>
        <ModelNote model={choices.model} />
        <fieldset className="choices">
          <legend>Which documents?</legend>
          {documents.length === 0 && <p>You have no documents yet.</p>}
          {documents.map((one) => (
            <div key={one.id} className="choice-row">
              <label className={one.usable ? "choice" : "choice off"}>
                <input
                  type="checkbox"
                  disabled={!one.usable}
                  checked={chosen.includes(one.version_id)}
                  onChange={(event) =>
                    setChosen(
                      event.target.checked
                        ? [...chosen, one.version_id]
                        : chosen.filter((id) => id !== one.version_id),
                    )
                  }
                />
                <span>
                  <b>{one.name}</b>
                  <span className="quiet">
                    {one.usable
                      ? `${plural(one.usable_words ?? 0, "word")} we can use`
                      : one.state === "reading"
                        ? "Still being read"
                        : one.state === "part_read"
                          ? "Part read. Look at what is missing first"
                          : "Not added"}
                  </span>
                </span>
              </label>
              {!one.usable && (
                <Link className="button" href="/studio">
                  Fix it
                </Link>
              )}
            </div>
          ))}
        </fieldset>
        <div className="stack tight">
          <label className="ask-label" htmlFor="goal">
            What should listeners be able to do afterwards?
          </label>
          <textarea
            id="goal"
            ref={field}
            className="field"
            rows={2}
            maxLength={300}
            placeholder="Follow a change from spec to pull request"
            value={goal}
            aria-invalid={!!missing}
            aria-describedby={missing ? "goal-problem" : undefined}
            onChange={(event) => {
              setGoal(event.target.value);
              setMissing("");
            }}
          />
          {missing && (
            <p id="goal-problem" className="wrong" role="alert">
              {missing}
            </p>
          )}
        </div>
        {cards(
          "Who is it for?",
          "persona",
          choices.personas,
          persona,
          setPersona,
        )}
        <Alert>{problem}</Alert>
        <div className="actions">
          <Link className="button" href="/studio">
            Back
          </Link>
          {choices.model.provider && (
            <button
              type="button"
              className="primary"
              disabled={busy || !chosen.length}
              onClick={next}
            >
              Next
            </button>
          )}
        </div>
      </div>
    );

  return (
    <div className="flow">
      <p className="quiet">New podcast · Step 2 of 2</p>
      <h1 ref={title} tabIndex={-1}>
        Format, length and voices
      </h1>
      {choices.model.provider === "fake" && <ModelNote model={choices.model} />}
      {poor && (
        <div className="alert stack" role="alert">
          <b>There is not enough text for a podcast. Add a document.</b>
          <p>A podcast needs at least 250 words that we can use.</p>
          <div className="row">
            <Link className="button" href="/studio">
              Add a document
            </Link>
          </div>
        </div>
      )}
      {limits && length !== null && (
        <>
          {cards(
            "What kind of podcast?",
            "format",
            choices.formats,
            template,
            setTemplate,
          )}
          <Length limits={limits} value={length} onChange={setLength} />
          <fieldset className="choices">
            <legend>Which voices?</legend>
            {Object.entries(HOSTS).map(([host, label]) => {
              const voice = previews.find((one) => one.id === voices[host]);
              return (
                <div className="pick" key={host}>
                  <label htmlFor={host}>{label}</label>
                  <select
                    id={host}
                    className="field"
                    value={voices[host]}
                    onChange={(event) =>
                      setVoices({ ...voices, [host]: event.target.value })
                    }
                  >
                    {choices.voices.map((one) => (
                      <option key={one.id} value={one.id}>
                        {one.label}
                      </option>
                    ))}
                  </select>
                  <button
                    type="button"
                    className="button"
                    disabled={!voice}
                    aria-label={`${heard === host ? "Stop" : "Listen to"} the voice of ${label}`}
                    onClick={() => voice && toggle(host, voice.preview)}
                  >
                    {heard === host ? "Stop" : "Listen"}
                  </button>
                </div>
              );
            })}
            {shared && (
              <p className="wrong" role="alert">
                Choose two different voices.
              </p>
            )}
          </fieldset>
          <details className="card">
            <summary>More choices</summary>
            <div className="stack">
              {cards("Tone", "tone", choices.tones, tone, setTone)}
              {chosen.length > 1 && (
                <label className="stack tight">
                  <b>If two documents disagree</b>
                  <select
                    className="field"
                    value={wins}
                    onChange={(event) => setWins(event.target.value)}
                  >
                    <option value="">Ask me</option>
                    {documents
                      .filter((one) => chosen.includes(one.version_id))
                      .map((one) => (
                        <option key={one.id} value={one.version_id}>
                          Follow {one.name}
                        </option>
                      ))}
                  </select>
                </label>
              )}
              <label className="stack tight">
                <b>Anything else?</b>
                <textarea
                  className="field"
                  rows={3}
                  maxLength={1000}
                  value={request}
                  onChange={(event) => setRequest(event.target.value)}
                />
                <span className="quiet">
                  This can change focus and tone. It cannot add facts.
                </span>
              </label>
            </div>
          </details>
        </>
      )}
      <Alert>{problem}</Alert>
      <div className="actions">
        <button type="button" className="button" onClick={() => setStep(1)}>
          Back
        </button>
        {limits && (
          <>
            <button
              type="button"
              className="primary"
              disabled={busy || shared || planned || !fits}
              onClick={() => void plan()}
            >
              Plan the podcast
            </button>
            {choices.model.host && (
              <p className="quiet">
                Text from your documents will be sent to {choices.model.host}
              </p>
            )}
          </>
        )}
      </div>
    </div>
  );
}

function Length({
  limits,
  value,
  onChange,
}: {
  limits: Limits;
  value: number;
  onChange: (minutes: number) => void;
}) {
  // What is typed, until it is a number that fits.
  const [typed, setTyped] = useState<string | null>(null);
  const { shortest, maximum } = limits;
  const marks = [
    ["Brief", Math.max(shortest, limits.brief)],
    ["Standard", Math.max(shortest, limits.standard)],
    ["Maximum", maximum],
  ] as const;
  const wrong =
    typed !== null && !(Number(typed) >= shortest && Number(typed) <= maximum);
  const set = (minutes: number) => {
    setTyped(null);
    onChange(minutes);
  };
  if (shortest > maximum)
    return (
      <Alert>
        These documents hold more rules than fit. Choose fewer documents.
      </Alert>
    );
  return (
    <fieldset className="choices length">
      <legend>How long?</legend>
      <div className="between">
        <input
          type="range"
          aria-label="Length in minutes"
          min={shortest}
          max={maximum}
          value={value}
          disabled={shortest === maximum}
          onChange={(event) => set(event.target.valueAsNumber)}
        />
        <label className="typed">
          <input
            className="field"
            inputMode="numeric"
            aria-label="Minutes"
            value={typed ?? value}
            aria-invalid={wrong}
            onChange={(event) => {
              setTyped(event.target.value);
              const minutes = Number(event.target.value);
              if (
                Number.isInteger(minutes) &&
                minutes >= shortest &&
                minutes <= maximum
              )
                onChange(minutes);
            }}
            onBlur={() => setTyped(null)}
          />
          minutes
        </label>
      </div>
      <div className="row">
        {marks.map(([label, minutes]) => (
          <button
            key={label}
            type="button"
            className="button"
            aria-pressed={value === minutes}
            onClick={() => set(minutes)}
          >
            {label}, {minutes}
          </button>
        ))}
      </div>
      {wrong && (
        <p className="wrong" role="alert">
          Choose from {shortest} to {minutes(maximum)}.
        </p>
      )}
      <p className="quiet">
        {limits.estimated ? "Estimated maximum" : "Maximum"} {minutes(maximum)},
        from {plural(limits.usable_words, "word")}.{" "}
        {limits.estimated
          ? "The plan shows the real maximum. It can be shorter, because a podcast is never padded."
          : "It is never padded."}
      </p>
      {value > PART_MINUTES && (
        <p>
          <b>
            This will be a series of {Math.ceil(value / PART_MINUTES)} episodes.
          </b>
        </p>
      )}
    </fieldset>
  );
}
