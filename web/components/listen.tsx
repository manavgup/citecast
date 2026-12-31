"use client";

import Link from "next/link";
import {
  useEffect,
  useMemo,
  useRef,
  useState,
  useSyncExternalStore,
} from "react";

import { api, ApiError } from "@/lib/api";
import { Session, type Snapshot } from "@/lib/session";
import { TwoElements } from "@/lib/sound";
import { previewApi } from "@/lib/studio";
import { clock } from "@/lib/timeline";
import { AskBox } from "./ask-box";
import { Chapters, MyQuestions } from "./lists";
import { ProblemView } from "./problem";
import { ResumeOffer } from "./resume-offer";
import { usePlayerKeys } from "./player-keys";
import { NewVersionOffer } from "./new-version";
import { SourcePanel } from "./source-panel";
import { TestModel } from "./studio/parts";
import { SourceViewer } from "./studio/source-viewer";
import { Transcript } from "./transcript";
import { Transport } from "./transport";
import { Alert, Button, Tag } from "./ui";
import { VoicesPanel, VoicesProgress } from "./voices-panel";

/** Each browser keeps its own place in an episode (ES-01 section 7). */
function deviceId(): string {
  const made = crypto.randomUUID();
  try {
    const known = localStorage.getItem("citecast-device");
    if (known) return known;
    localStorage.setItem("citecast-device", made);
  } catch {
    // Storage is switched off. This visit is then a device of its own.
  }
  return made;
}

export function Listen({
  version,
  preview = false,
  chapter = 1,
}: {
  version: string;
  /** The finished chapters of a podcast that nobody has approved yet. */
  preview?: boolean;
  /** Where a preview starts. */
  chapter?: number;
}) {
  const [session, setSession] = useState<Session | null>(null);
  const [problem, setProblem] = useState<"" | "missing" | "failed" | "empty">(
    "",
  );
  const [tries, setTries] = useState(0);

  useEffect(() => {
    let current: Session | null = null;
    let gone = false;
    const start = async () => {
      const calls = preview ? previewApi(version) : api;
      const branch = preview ? version : await api.open(version);
      const device = deviceId();
      const [playlist, place] = await Promise.all([
        calls.playlist(branch),
        // Not opened without it. The start would then be saved over the listener's place.
        calls.progress(branch, device),
      ]);
      if (gone) return;
      if (!playlist.items.length) return setProblem("empty");
      current = new Session(
        calls,
        new TwoElements(),
        playlist,
        device,
        place.position,
        undefined,
        place.other_device,
      );
      const { chapters } = current.read().timeline;
      const start = chapters.find((one) => one.number === chapter);
      if (preview && start) current.seek(start.at + 0.01);
      // A newer version offered on an earlier visit is not offered again.
      const seen = rememberedOffer(playlist.branch_id);
      if (seen && seen === playlist.newer_version_id) current.keepCopy();
      setSession(current);
    };
    start().catch((error: unknown) => {
      const missing = error instanceof ApiError && error.status === 404;
      if (!gone) setProblem(missing ? "missing" : "failed");
    });
    const hide = () => {
      if (document.hidden) current?.save();
    };
    const leave = () => current?.save();
    document.addEventListener("visibilitychange", hide);
    window.addEventListener("pagehide", leave);
    return () => {
      gone = true;
      document.removeEventListener("visibilitychange", hide);
      window.removeEventListener("pagehide", leave);
      current?.close();
    };
  }, [version, preview, chapter, tries]);

  if (problem)
    return (
      <div role="alert" className="alert">
        <p style={{ marginBottom: 12 }}>
          {problem === "missing"
            ? "This episode does not exist, or you do not have access to it."
            : problem === "empty"
              ? "No chapter is finished yet."
              : "This episode could not open. Your place is saved."}
        </p>
        <div className="row">
          {problem === "failed" && (
            <button
              type="button"
              className="primary"
              onClick={() => {
                setProblem("");
                setTries(tries + 1);
              }}
            >
              Try again
            </button>
          )}
          <Link className="button" href={preview ? `/studio/${version}` : "/"}>
            {preview ? "Back" : "Back to episodes"}
          </Link>
        </div>
      </div>
    );
  if (!session) return <p role="status">Opening the episode</p>;
  return <Player session={session} preview={preview ? version : null} />;
}

/** After a refresh, a crash or another device, the listener says where to go on (ES-01 section 7). */
function PlaceOffer({ session, now }: { session: Session; now: Snapshot }) {
  if (!now.offer) return null;
  if (now.offer.kind === "resume")
    return (
      <ResumeOffer
        onResume={() => session.resume()}
        onStartOver={() => session.seek(0)}
      />
    );
  return (
    <Alert>
      <p>You listened later on another device.</p>
      <div className="row" style={{ marginTop: 12 }}>
        <Button variant="primary" onClick={() => session.continueOther()}>
          Continue from the other device
        </Button>
        <Button onClick={() => session.stayHere()}>Stay here</Button>
      </div>
    </Alert>
  );
}

const TABS = ["Transcript", "Chapters", "My questions"] as const;

function Player({
  session,
  preview,
}: {
  session: Session;
  /** The version that is only previewed. */
  preview: string | null;
}) {
  const now = useSyncExternalStore(
    session.subscribe,
    session.read,
    session.read,
  );
  const { playlist, timeline, heard } = now;
  const [tab, setTab] = useState<(typeof TABS)[number]>("Transcript");
  const [following, setFollowing] = useState(true);
  const [cited, setCited] = useState<string | null>(null);
  const [page, setPage] = useState<string | null>(null);
  const [sourceOpen, setSourceOpen] = useState(true);
  const [asked, setAsked] = useState(false);
  const tabs = useRef<HTMLDivElement>(null);
  const [voices, setVoices] = useState(false);
  const opener = useRef<HTMLButtonElement>(null);
  const line = timeline.lines[heard.index];
  const chapter = timeline.chapters.find((c) => c.number === line?.chapter);

  usePlayerKeys(session);
  useKeepFocus();
  // Once: also if the listener leaves it, and comes back another day (T-PLY-19).
  useEffect(() => {
    if (now.newerOffer) rememberOffer(playlist.branch_id, now.newerOffer);
  }, [now.newerOffer, playlist.branch_id]);
  useLockScreen(session, playlist.title, now.playing);
  useLookForNewer(session, !preview);

  // The source of the line being spoken, or of the last line that had one.
  const latest = useMemo(() => {
    for (let n = heard.index; n >= 0; n--) {
      const cites = timeline.lines[n]?.citations;
      if (cites?.[0]) return cites[0];
    }
    return null;
  }, [timeline, heard.index]);
  const passage = playlist.passages[cited ?? latest ?? ""];
  const showSource = Boolean(passage) && sourceOpen;

  const closeSource = () => {
    setSourceOpen(false);
    setAsked(false);
    // Opened again, it follows the voice.
    setCited(null);
  };
  useEffect(() => {
    // Escape belongs to what is on top.
    if (!showSource || voices || page) return;
    const hide = (event: KeyboardEvent) => {
      const on = event.target;
      const typing = on instanceof Element && on.closest("input, textarea");
      if (event.key === "Escape" && !typing) closeSource();
    };
    window.addEventListener("keydown", hide);
    return () => window.removeEventListener("keydown", hide);
  }, [showSource, voices, page]);

  /** With the title on a desktop. A phone has it by the play controls, which do not scroll away. */
  const voicesButton = (look: string) => (
    <button
      type="button"
      className={look}
      aria-expanded={voices}
      onClick={(event) => {
        opener.current = event.currentTarget;
        setVoices(!voices);
      }}
    >
      Voices
    </button>
  );

  // With the question box, which is always on the screen. The top of the page is not.
  const offer = now.newerOffer ? (
    <NewVersionOffer
      version={now.newerOffer}
      onKeep={() => session.keepCopy()}
      onOpen={() => {}}
    />
  ) : now.offer ? (
    <PlaceOffer session={session} now={now} />
  ) : null;

  return (
    <>
      <div className="player-head">
        <div>
          <p className="quiet">
            {playlist.made_from_documents
              ? "Made from documents"
              : "Sample episode"}
            {chapter &&
              ` · Chapter ${timeline.chapters.indexOf(chapter) + 1} of ${timeline.chapters.length}`}
            {timeline.added >= 0.5 && ` · ${clock(timeline.added)} added`}
          </p>
          <h1>{playlist.title}</h1>
          {playlist.label && <p className="quiet">{playlist.label}</p>}
        </div>
        <div className="row">
          <Tag>AI-generated</Tag>
          {timeline.added > 0 && (
            <>
              <Tag tone="blue">Your copy</Tag>
              <button
                type="button"
                className="button"
                onClick={() => session.hearOriginal(true)}
              >
                Hear the original
              </button>
            </>
          )}
          {now.original && (
            <>
              <Tag>Original</Tag>
              <button
                type="button"
                className="button"
                onClick={() => session.hearOriginal(false)}
              >
                Back to my copy
              </button>
            </>
          )}
          {!preview && voicesButton("button voices-head")}
          {passage && !sourceOpen && !voices && (
            <Button
              onClick={() => {
                setSourceOpen(true);
                setAsked(true);
              }}
              aria-controls="source-panel"
            >
              Show source
            </Button>
          )}
        </div>
      </div>
      {playlist.test_model && <TestModel />}
      <div className="deck">
        {preview && (
          <p className="preview-note between">
            Preview, not approved
            <Link href={`/studio/${preview}`}>Back to Studio</Link>
          </p>
        )}
        <Transport session={session} now={now} />
        {!preview && <VoicesProgress session={session} now={now} />}
        <div
          className="tabs"
          role="tablist"
          aria-label="Episode"
          ref={tabs}
          onKeyDown={(event) => {
            const step = { ArrowRight: 1, ArrowLeft: -1 }[event.key];
            if (!step) return;
            event.stopPropagation();
            const to = (TABS.indexOf(tab) + step + TABS.length) % TABS.length;
            setTab(TABS[to] ?? "Transcript");
            tabs.current?.querySelectorAll("button")[to]?.focus();
          }}
        >
          {TABS.map((name) => (
            <button
              key={name}
              type="button"
              role="tab"
              id={`tab-${name}`}
              aria-selected={tab === name}
              aria-controls="panel"
              tabIndex={tab === name ? 0 : -1}
              onClick={() => setTab(name)}
            >
              {name}
            </button>
          ))}
          {!preview && voicesButton("plain voices-deck")}
          {tab === "Transcript" && !following && (
            <Button onClick={() => setFollowing(true)}>
              Back to current word
            </Button>
          )}
        </div>
      </div>
      <div className="columns">
        <section
          className="card"
          id="panel"
          role="tabpanel"
          aria-labelledby={`tab-${tab}`}
        >
          {tab === "Transcript" && (
            <Transcript
              session={session}
              now={now}
              following={following}
              onScrollAway={() => setFollowing(false)}
              onCite={(id) => {
                setCited(id);
                setVoices(false);
                setSourceOpen(true);
              }}
            />
          )}
          {tab === "Chapters" && (
            <Chapters
              now={now}
              onPlay={(at) => {
                session.seek(at);
                session.play();
              }}
            />
          )}
          {tab === "My questions" && (
            <MyQuestions session={session} now={now} />
          )}
        </section>
        {voices && (
          <VoicesPanel
            session={session}
            now={now}
            onClose={() => {
              setVoices(false);
              opener.current?.focus({ preventScroll: true });
            }}
          />
        )}
        {showSource && passage && !voices && (
          <SourcePanel
            passage={passage}
            chosen={cited !== null}
            asked={asked || cited !== null}
            onOpen={() => setPage(passage.id)}
            onClose={closeSource}
          />
        )}
      </div>
      {page && (
        <SourceViewer open={{ quote: page }} onClose={() => setPage(null)} />
      )}
      {preview ? (
        <PreviewFoot session={session} now={now} />
      ) : (
        <AskBox
          session={session}
          now={now}
          hideRemove={tab === "My questions"}
          offer={offer}
        />
      )}
      <p className="quiet" style={{ margin: "4px 0 20px" }}>
        {playlist.about}
      </p>
    </>
  );
}

/** In place of the question box. What goes wrong with the sound is still told. */
function PreviewFoot({ session, now }: { session: Session; now: Snapshot }) {
  return (
    <section className="ask" aria-label="Questions">
      {now.problem && <ProblemView session={session} problem={now.problem} />}
      <p className="quiet">Questions open after publication</p>
    </section>
  );
}

const OFFER_KEY = "citecast-offer";
const LOOK_MS = 60_000;

function rememberedOffer(branch: string): string | null {
  try {
    return localStorage.getItem(`${OFFER_KEY}:${branch}`);
  } catch {
    return null;
  }
}

function rememberOffer(branch: string, version: string) {
  try {
    localStorage.setItem(`${OFFER_KEY}:${branch}`, version);
  } catch {
    // Storage is switched off. The offer still appears only once in this visit.
  }
}

/** A button that removes itself takes the keyboard's place with it. Then the play button gets it. */
function useKeepFocus() {
  const last = useRef<Element | null>(null);
  useEffect(() => {
    const into = (event: FocusEvent) =>
      (last.current = event.target as Element);
    window.addEventListener("focusin", into);
    return () => window.removeEventListener("focusin", into);
  }, []);
  useEffect(() => {
    if (!last.current || last.current.isConnected) return;
    last.current = null;
    if (document.activeElement !== document.body) return;
    document
      .querySelector<HTMLElement>(".controls .icon-button")
      ?.focus({ preventScroll: true });
  });
}

/** Publishing a new version does not change this copy, so the player looks for it. */
function useLookForNewer(session: Session, on: boolean) {
  useEffect(() => {
    if (!on) return;
    const look = () => {
      if (!document.hidden) void session.look();
    };
    const timer = window.setInterval(look, LOOK_MS);
    document.addEventListener("visibilitychange", look);
    return () => {
      window.clearInterval(timer);
      document.removeEventListener("visibilitychange", look);
    };
  }, [session, on]);
}

/** Play controls on a locked phone and on headsets. */
function useLockScreen(session: Session, title: string, playing: boolean) {
  useEffect(() => {
    if (!("mediaSession" in navigator)) return;
    const media = navigator.mediaSession;
    media.metadata = new MediaMetadata({ title, artist: "Citecast" });
    const actions: [MediaSessionAction, () => void][] = [
      ["play", () => session.play()],
      ["pause", () => session.pause()],
      ["seekbackward", () => session.skip(-15)],
      ["seekforward", () => session.skip(15)],
    ];
    actions.forEach(([name, act]) => media.setActionHandler(name, act));
    return () =>
      actions.forEach(([name]) => media.setActionHandler(name, null));
  }, [session, title]);
  useEffect(() => {
    if ("mediaSession" in navigator)
      navigator.mediaSession.playbackState = playing ? "playing" : "paused";
  }, [playing]);
}
