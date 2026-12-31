// Decides what plays next (ES-01 section 4). It calls the API and the sound through the parts it
// is given, so the rules can be tested without a browser.
import { ApiError, type Api } from "./api";
import type { Heard, Sound } from "./sound";
import {
  buildTimeline,
  carryOver,
  findPosition,
  locate,
  positionOf,
  type Line,
  type Timeline,
} from "./timeline";
import type { Later, Playlist, Position, Question } from "./types";
import { partToFinish } from "./voices";

/** How long a listener waits for an answer before the podcast goes on. */
export const PATIENCE_MS = 8000;
const POLL_MS = 300;
const LONGEST_POLL_MS = 5000;
const SAVE_MS = 10_000;

export type Notice =
  // Sent, and the host is finishing a sentence.
  | { kind: "next"; text: string }
  | { kind: "checking"; text: string; step?: Question["step"] }
  // The podcast went on. The answer will be offered.
  | { kind: "later"; text: string }
  | { kind: "ready"; text: string; question: string }
  | { kind: "waiting"; text: string }
  | { kind: "not_covered"; text: string; said: string | null; reason?: string }
  | { kind: "part"; question: string; missing: string }
  // The script says more about it later.
  | { kind: "more"; question: string; place: Later }
  // After a jump to that place.
  | { kind: "back"; place: Position }
  | {
      kind: "text_only";
      text: string;
      said: string;
      question: string;
      test?: boolean;
    }
  // "unsent" is there if the server never got the question.
  | {
      kind: "failed";
      text: string;
      question: string | null;
      unsent?: Asked;
      /** Why the server refused it. */
      code?: string;
    }
  | { kind: "remove"; question: string; followups: number }
  /** Something else that was asked of the server did not work. */
  | { kind: "trouble" };

/** What stops the sound. The question that is being answered is told apart from this. */
export type Problem =
  // The audio has not loaded yet. It goes on by itself.
  | "waiting"
  // The browser wants a press on Play first.
  | "blocked"
  // Two tries, and this part still does not load.
  | "failed"
  // The listener may no longer hear this episode.
  | "removed";

/** These wait for the listener. A message about progress must not push them away. */
const NEEDS_ACTION: Notice["kind"][] = [
  "ready",
  "not_covered",
  "part",
  "more",
  "back",
  "text_only",
  "failed",
  "remove",
];

/** After a refresh, crash or another device (ES-01 section 7, PLY-006). */
export type Offer =
  { kind: "resume" } | { kind: "other_device"; position: Position };

export type Snapshot = {
  playlist: Playlist;
  timeline: Timeline;
  heard: Heard;
  playing: boolean;
  ended: boolean;
  rate: number;
  notice: Notice | null;
  problem: Problem | null;
  /** Only the script is played and shown. The saved copy stays as it is (ES-01 section 6). */
  original: boolean;
  /** The newer published version being offered, or null if there is none or it was kept. */
  newerOffer: string | null;
  offer: Offer | null;
};

type Pending = {
  id: string | null;
  text: string;
  // Rule 1: asked while paused, so pause again after the answer.
  pauseAfter: boolean;
  // The sentence it was asked in has ended, and the script waits.
  held: boolean;
  // The podcast went on without the answer.
  late: boolean;
  // Its answer comes before the sentence it was asked in, not after it.
  spoken?: boolean;
};

type Asked = {
  text: string;
  anchor: Position;
  request: string;
  input?: "voice";
};

/** Where the listener started to talk, and whether it was playing there. */
export type Talk = { anchor: Position; playing: boolean };

/** The hosts say something that is not in the copy. */
export type Speech = { pause: () => void; play: () => void; stop: () => void };

export type Clock = {
  after: (ms: number, run: () => void) => () => void;
  newId: () => string;
};

export const realClock: Clock = {
  after: (ms, run) => {
    const timer = window.setTimeout(run, ms);
    return () => clearTimeout(timer);
  },
  newId: () => crypto.randomUUID(),
};

/** Addresses have a new signature in each load. */
const unsigned = (playlist: Playlist) =>
  JSON.stringify(playlist).replace(/\?[^"]*signature=[^"]*/g, "");

const samePlace = (a: Position, b: Position) =>
  a.segment_version_id === b.segment_version_id &&
  a.sentence_id === b.sentence_id &&
  a.word === b.word;

export class Session {
  snapshot: Snapshot;
  private listeners = new Set<() => void>();
  private pending: Pending | null = null;
  /** What to ask when the question before it is done. */
  private queue: (() => void)[] = [];
  /** The key of the line to stop after. It outlives a new playlist, unlike a number. */
  private hold: string | null = null;
  /** Where to go back to after a late answer, and whether it was playing there. */
  private returnTo: {
    position: Position;
    playing: boolean;
    /** The key of the last line of the late answer. */
    end: string | null;
  } | null = null;
  /** The newest version of the copy that this player has heard of. */
  private wanted = 0;
  /** How many loads of the copy have begun, and the newest one that was used. */
  private loads = 0;
  private loaded = 0;
  /** New addresses are being loaded. Whether to play after that is what the listener did last. */
  private recovering: { play: boolean } | null = null;
  /** Where a file failed, to notice that it fails there again. */
  private broken: { file: string; time: number } | null = null;
  /** A newer published version is offered once. Keeping the copy does not offer it again. */
  private offered: string | null = null;
  private later: Notice[] = [];
  private stops: Record<string, () => void> = {};
  private speaking: Speech | null = null;
  /** The lines that finish in their old voice. */
  private finishing: Line[] = [];
  private closed = false;
  private unfollow: () => void;

  constructor(
    private api: Api,
    private sound: Sound,
    playlist: Playlist,
    private device: string,
    start: Position | null = null,
    private clock: Clock = realClock,
    other: Position | null = null,
  ) {
    const timeline = buildTimeline(playlist);
    this.snapshot = {
      playlist,
      timeline,
      heard: { index: 0, word: 0, time: 0 },
      playing: false,
      ended: false,
      rate: 1,
      notice: null,
      problem: null,
      original: false,
      newerOffer: null,
      offer: other
        ? { kind: "other_device", position: other }
        : start
          ? { kind: "resume" }
          : null,
    };
    sound.onMove = (heard) => {
      // New lines can move the place in the list without playing anything.
      const ended = this.snapshot.ended && !sound.playing;
      const playing = this.speaking
        ? this.snapshot.playing
        : sound.playing || !!this.recovering?.play;
      this.set({ heard, playing, ended });
      // Heard past the place that failed. If it fails there again later, that is a new failure.
      const { broken } = this;
      if (
        sound.playing &&
        broken?.file === this.line()?.file &&
        heard.time > (broken?.time ?? 0) + 1
      )
        this.broken = null;
      const key = this.line()?.key;
      const inside = this.finishing.some((line) => line.key === key);
      // Later, because the sound may be in the middle of a move.
      if (this.finishing.length && !(sound.playing && inside))
        this.after("newVoice", 0, () => {
          const { playlist, original } = this.snapshot;
          this.lay(playlist, original);
        });
    };
    sound.onWait = (waiting) => {
      if (waiting) this.tellProblem("waiting");
      else if (this.snapshot.problem === "waiting") this.tellProblem(null);
    };
    sound.onHeld = () => this.held();
    sound.onEnd = () => {
      this.set({ playing: false, ended: true });
      this.save();
    };
    sound.onTrouble = (kind, wasPlaying) => {
      if (kind === "blocked") {
        this.rest();
        this.tellProblem(kind);
      } else void this.recover(wasPlaying);
    };
    const place = start ? findPosition(timeline.lines, start) : null;
    sound.setLines(timeline.lines, place?.index ?? 0, false);
    if (place) sound.go(place.index, place.time);
    // Asked before the page was closed or loaded again.
    const open = playlist.questions.findLast(
      (q) => q.state === "captured" || q.state === "preparing",
    );
    if (open) this.expect(open.question_id, open.text);
    this.considerOffer();
    this.unfollow = api.follow(
      playlist.branch_id,
      playlist.version,
      (version) => this.changed(version),
    );
  }

  /** Waits for an answer without stopping the podcast. */
  private expect(id: string, text: string) {
    this.pending = { id, text, pauseAfter: false, held: true, late: true };
    this.set({ notice: { kind: "later", text } });
    this.poll();
  }

  /** The copy has a new version. Changes made here are loaded where they are made. */
  private changed(version: number) {
    this.wanted = Math.max(this.wanted, version);
    void this.catchUp();
  }

  /**
   * Looks for a newer published version. Publishing does not change this copy (BRN-016),
   * so the branch version stays the same and the event stream stays quiet.
   */
  async look() {
    if (this.closed) return;
    await this.reload(true).catch(() => {});
  }

  /** Stay on this copy. The offer is not shown again for this newer version. */
  keepCopy() {
    this.set({ newerOffer: null });
  }

  /** Offer a newer published version once. The copy and its questions stay as they are. */
  private considerOffer() {
    const newer = this.snapshot.playlist.newer_version_id;
    if (!newer || this.offered === newer) return;
    this.offered = newer;
    this.set({ newerOffer: newer });
  }

  /** Loads until the copy is as new as the newest version heard of. */
  private async catchUp(wait = 500) {
    if (this.closed || this.snapshot.playlist.version >= this.wanted) return;
    // Playback goes on with what is loaded if this fails (PLY-005).
    await this.reload().catch(() => {});
    if (this.over() || this.snapshot.playlist.version >= this.wanted) return;
    this.after("catchUp", wait, () => this.catchUp(Math.min(wait * 2, 30_000)));
  }

  subscribe = (listener: () => void) => {
    this.listeners.add(listener);
    return () => this.listeners.delete(listener);
  };
  read = () => this.snapshot;

  private set(change: Partial<Snapshot>) {
    this.snapshot = { ...this.snapshot, ...change };
    this.listeners.forEach((listener) => listener());
  }

  /** Says how things are going, unless something waits for the listener. */
  private status(notice: Notice | null) {
    const now = this.snapshot.notice;
    if (!now || !NEEDS_ACTION.includes(now.kind)) this.set({ notice });
  }

  /** Tells something that waits for the listener. One at a time. */
  private tell(notice: Notice) {
    const now = this.snapshot.notice;
    if (now && NEEDS_ACTION.includes(now.kind)) this.later.push(notice);
    else this.set({ notice });
  }

  /** Shows this now. What it covers comes back after it. */
  private show(notice: Notice) {
    const now = this.snapshot.notice;
    if (now && NEEDS_ACTION.includes(now.kind)) this.later.unshift(now);
    this.set({ notice });
  }

  /** Takes away what no longer applies, whether it is on screen or waits. */
  private drop(which: (notice: Notice) => boolean) {
    this.later = this.later.filter((notice) => !which(notice));
    const now = this.snapshot.notice;
    if (now && which(now)) this.dismiss();
  }

  private tellProblem(problem: Problem | null) {
    // Nothing that happens later gives access back.
    if (this.snapshot.problem !== "removed") this.set({ problem });
  }

  /** The page has closed, or the listener may no longer hear this episode. */
  private over(): boolean {
    return this.closed || this.snapshot.problem === "removed";
  }

  private line(): Line | undefined {
    return this.snapshot.timeline.lines[this.snapshot.heard.index];
  }

  // --- Play controls ---------------------------------------------------------------------------

  play() {
    if (this.over()) return;
    // Pressing Play again is a new try.
    this.broken = null;
    if (this.snapshot.offer) this.set({ offer: null });
    if (this.speaking) {
      this.speaking.play();
      this.set({ playing: true });
      return;
    }
    if (this.snapshot.ended) this.sound.go(0, 0);
    // Rule 2: playing while an answer is being prepared makes it a late answer.
    if (this.pending?.held && !this.pending.late) {
      this.goOn();
      if (this.returnTo) this.returnTo.playing = true;
      return this.carryOn();
    }
    this.start();
  }

  private start() {
    // Something that was being loaded or sent can end after the page has closed.
    if (this.closed) return;
    if (this.over()) return this.rest();
    if (this.snapshot.problem !== "waiting") this.tellProblem(null);
    this.set({ playing: true, ended: false });
    // The file that failed would fail again before its new address is here.
    if (this.recovering) {
      this.recovering.play = true;
      this.tellProblem("waiting");
    } else this.sound.play();
    this.saveSoon();
  }

  /** Nothing plays, and nothing starts by itself. */
  private rest() {
    if (this.recovering) this.recovering.play = false;
    if (this.snapshot.problem === "waiting") this.tellProblem(null);
    this.set({ playing: false });
  }

  pause() {
    const { pending } = this;
    if (this.speaking) this.speaking.pause();
    else if (pending?.held && !pending.late) {
      // Silent until the answer comes. Pausing here means that it must not start by itself.
      this.goOn();
      if (this.returnTo) {
        this.returnTo.playing = false;
        this.carryOn();
      }
    } else this.sound.pause();
    this.rest();
    this.save();
  }

  toggle() {
    if (this.snapshot.playing) this.pause();
    else this.play();
  }

  /** To a time in the listener's copy. */
  seek(seconds: number) {
    const { timeline } = this.snapshot;
    const to = Math.min(Math.max(0, seconds), timeline.total - 0.1);
    const place = locate(timeline, to);
    this.goTo(place.index, place.time);
  }

  skip(seconds: number) {
    this.seek(this.time() + seconds);
  }

  goToWord(index: number, word: number) {
    const line = this.snapshot.timeline.lines[index];
    if (!line) return;
    const place = findPosition(
      this.snapshot.timeline.lines,
      positionOf(line, word),
    );
    if (place) this.goTo(place.index, place.time);
  }

  private goTo(index: number, time: number) {
    if (this.over()) return;
    if (this.snapshot.offer) this.set({ offer: null });
    const { ended } = this.snapshot;
    this.leaveFor(() => {
      this.returnTo = null;
      this.sound.go(index, time);
      this.set({ ended: false });
      if (this.snapshot.problem === "failed") this.tellProblem(null);
      return ended;
    });
  }

  /** Ends what the hosts say or wait for, and moves. Plays there if it played, or if move says so. */
  private leaveFor(move: () => boolean) {
    const { playing } = this.snapshot;
    // Silent only because an answer was being looked for. Moving ends that wait (rule 2).
    const { pending } = this;
    const waited = pending?.held && !pending.late && !pending.pauseAfter;
    const interrupted = this.interrupt();
    this.goOn();
    this.setHold(null);
    if (move() || waited || (interrupted && playing)) this.start();
    this.save();
    if (interrupted) this.askNext();
  }

  /** "Hear the original" and "Back to my copy", at the same word (ES-01 section 6). */
  hearOriginal(original: boolean) {
    if (this.over() || original === this.snapshot.original) return;
    this.leaveFor(() => {
      this.lay(this.snapshot.playlist, original);
      // From a late answer, the place is where the listener would go back to.
      const back = this.returnTo;
      this.returnTo = null;
      const { lines } = this.snapshot.timeline;
      const place = back && findPosition(lines, back.position);
      if (place) this.sound.go(place.index, place.time);
      this.forgetFailure();
      return false;
    });
  }

  /** Goes on after the file that does not load. */
  skipPart() {
    if (this.over()) return;
    const { lines } = this.snapshot.timeline;
    const { index } = this.snapshot.heard;
    const file = lines[index]?.file;
    const next = lines.findIndex((l, n) => n > index && l.file !== file);
    const stop = lines.findIndex((line) => line.key === this.hold);
    if (this.snapshot.problem === "failed") this.tellProblem(null);
    if (stop >= index && (next < 0 || stop < next)) {
      // The place to stop is in the part that is skipped, so this counts as reaching it.
      const after = lines[stop + 1];
      if (after) this.sound.go(stop + 1, after.start);
      this.held();
    } else if (next < 0) this.set({ playing: false, ended: true });
    else if (stop < 0) {
      this.goTo(next, lines[next]?.start ?? 0);
      this.start();
    } else {
      this.sound.go(next, lines[next]?.start ?? 0);
      this.applyHold();
      this.start();
    }
    this.save();
  }

  private setHold(key: string | null) {
    this.hold = key;
    this.applyHold();
  }

  /** Again after every change of the lines or the place, because both forget it. */
  private applyHold() {
    const { lines } = this.snapshot.timeline;
    const index = lines.findIndex((line) => line.key === this.hold);
    this.sound.stopAfter(index < 0 ? null : index);
    if (this.hold === null || index >= this.snapshot.heard.index) return;
    // The place to stop has gone by, or was removed.
    this.hold = null;
    this.sound.stopAfter(null);
    if (this.returnTo && index < 0) {
      const { playing } = this.snapshot;
      this.returnTo.playing &&= playing;
      this.goOn();
      this.carryOn();
      return;
    }
    this.returnTo = null;
    this.goOn();
  }

  time(): number {
    const line = this.line();
    if (!line) return 0;
    const inside = this.snapshot.heard.time - line.start;
    return line.at + Math.min(Math.max(0, inside), line.end - line.start);
  }

  setRate(rate: number) {
    this.sound.setRate(rate);
    this.set({ rate });
  }

  // --- Asking ----------------------------------------------------------------------------------

  /** Silent at once, before the browser asks for the microphone (PLY-009). */
  talk(): Talk | null {
    const line = this.line();
    if (this.over() || !line) return null;
    const { pending } = this;
    // Silent only because an answer was being looked for.
    const waited = !!pending?.held && !pending.late && !pending.pauseAfter;
    const { playing, heard } = this.snapshot;
    this.pause();
    return { anchor: positionOf(line, heard.word), playing: playing || waited };
  }

  /** Nothing was asked after all. */
  talked(talk: Talk) {
    if (talk.playing && !this.snapshot.playing) this.play();
  }

  async ask(text: string, talk?: Talk) {
    const words = text.trim();
    if (!words || this.over()) return;
    this.hearOriginal(false);
    const line = this.line();
    if (!line) return;
    const anchor = talk?.anchor ?? positionOf(line, this.snapshot.heard.word);
    const asked: Asked = { text: words, anchor, request: this.clock.newId() };
    this.save();
    if (talk) asked.input = "voice";
    if (this.pending) {
      // Rule 8: one question at a time. It keeps the place where it was asked.
      this.queue.push(() => void this.sendLate(asked));
      this.status({ kind: "waiting", text: words });
      if (talk) this.talked(talk);
      return;
    }
    // The listener went on, or moved, while it was being written down. So the answer is offered.
    const here = positionOf(line, this.snapshot.heard.word);
    if (talk && (this.snapshot.playing || !samePlace(here, talk.anchor)))
      return this.sendLate(asked);
    const wasPlaying = talk?.playing ?? this.snapshot.playing;
    // Typed while it plays: the sentence ends first.
    const goesOn = this.snapshot.playing;
    this.pending = {
      id: null,
      text: words,
      pauseAfter: !wasPlaying,
      held: !goesOn,
      late: false,
      spoken: !!talk,
    };
    const now = this.snapshot.notice;
    if (now?.kind === "ready") this.later.unshift(now);
    this.set({
      notice: { kind: goesOn ? "next" : "checking", text: words },
    });
    if (goesOn) this.setHold(this.holdAt());
    else if (wasPlaying) this.waitAWhile(this.pending);
    await this.submit(this.pending, asked);
  }

  private async submit(pending: Pending, asked: Asked) {
    try {
      pending.id = await this.send(asked);
      // Cancelled while it was being sent.
      if (this.pending !== pending)
        void this.api.cancel(pending.id).catch(() => {});
      else this.poll();
    } catch (error) {
      if (this.pending !== pending) return;
      const { text } = asked;
      const code = error instanceof ApiError ? error.code : undefined;
      this.finish({
        kind: "failed",
        text,
        question: null,
        unsent: asked,
        code,
      });
      // The question box then says why nothing can be asked.
      if (code === "questions_off" || code === "no_model")
        void this.reload().catch(() => {});
      this.askNext();
    }
  }

  /** The line to stop after: this one, or the end of the answer that is playing (rule 7). */
  private holdAt(): string | null {
    const { lines } = this.snapshot.timeline;
    const { index } = this.snapshot.heard;
    const question = lines[index]?.question;
    let last = index;
    while (
      question &&
      lines[last + 1]?.question === question &&
      lines[last + 1]?.origin !== "bridge"
    )
      last++;
    return lines[last]?.key ?? null;
  }

  private async send(asked: Asked): Promise<string> {
    // The same request ID each time, so sending twice never asks twice.
    for (let tries = 0; ; tries++) {
      const { branch_id, version } = this.snapshot.playlist;
      const body = {
        request_id: asked.request,
        branch_version: version,
        text: asked.text,
        anchor: asked.anchor,
        ...(asked.input && { input: asked.input }),
      };
      try {
        return await this.api.ask(branch_id, body);
      } catch (error) {
        const stale =
          error instanceof ApiError && error.code === "stale_branch";
        const lost = error instanceof ApiError && error.status === 0;
        const gone =
          error instanceof ApiError && error.code === "anchor_not_found";
        if (tries >= 2 || !(stale || lost || gone)) throw error;
        if (stale || gone) await this.reload();
        const line = this.line();
        // Its sentence was removed, so it is asked here instead (ES-02 section 8).
        if (gone && line)
          asked.anchor = positionOf(line, this.snapshot.heard.word);
      }
    }
  }

  /** Asks for the state of the question, less often while the server cannot be reached. */
  private poll(wait = POLL_MS) {
    this.after("poll", wait, async () => {
      const pending = this.pending;
      if (!pending?.id) return;
      const again = Math.min(wait * 2, LONGEST_POLL_MS);
      let question: Question;
      try {
        question = await this.api.question(pending.id);
        // Loaded first, so that a failure here is tried again like any other.
        if (this.pending === pending && question.state === "inserted")
          await this.reload();
      } catch {
        if (!this.over()) this.poll(again);
        return;
      }
      if (this.closed || this.pending !== pending) return;
      if (question.state === "captured" || question.state === "preparing") {
        const { notice } = this.snapshot;
        if (notice?.kind === "checking" && notice.step !== question.step)
          this.set({ notice: { ...notice, step: question.step } });
        this.poll();
      } else this.answered(pending, question);
    });
  }

  /** Playback reached the line it had to stop after. */
  private held() {
    this.hold = null;
    const { pending } = this;
    if (pending && !pending.held && !pending.late) {
      pending.held = true;
      this.set({
        playing: false,
        notice: { kind: "checking", text: pending.text },
      });
      this.waitAWhile(pending);
      return;
    }
    this.set({ playing: false });
    if (this.returnTo) this.carryOn();
  }

  private waitAWhile(pending: Pending) {
    this.after("patience", PATIENCE_MS, () => {
      if (this.pending !== pending || pending.late) return;
      this.goOn();
      this.carryOn();
    });
  }

  /** On with the podcast: where a late answer was asked for, or right here. */
  private carryOn() {
    if (this.closed) return;
    const back = this.returnTo;
    this.returnTo = null;
    const { lines } = this.snapshot.timeline;
    const place = back && findPosition(lines, back.position);
    if (place) this.sound.go(place.index, place.time);
    if (back) this.setHold(null);
    if (back && !back.playing) {
      this.sound.pause();
      this.rest();
    } else this.start();
  }

  /** Stops waiting. The answer is offered when it comes (PLY-012). */
  private goOn() {
    const pending = this.pending;
    if (!pending || pending.late) return;
    pending.late = true;
    this.stops.patience?.();
    // Once it has stopped there, that place is behind the listener.
    this.setHold(pending.held ? null : (this.returnTo?.end ?? null));
    this.status({ kind: "later", text: pending.text });
  }

  private answered(pending: Pending, question: Question) {
    const id = question.question_id;
    const { text } = pending;
    switch (question.state) {
      case "inserted":
        this.pending = null;
        this.stops.patience?.();
        this.dismissStatus();
        if (pending.late) this.offer(id, text);
        else if (pending.pauseAfter && !pending.spoken) this.playThrough(id);
        else if (pending.held) this.playAnswer(id);
        // Otherwise it follows the sentence that is still playing.
        else this.endAt(id);
        if (pending.pauseAfter && pending.spoken && !pending.late) {
          this.setHold(this.lastOf(id));
          if (this.returnTo) this.returnTo.playing = false;
        }
        if (question.result.partly)
          this.tell({
            kind: "part",
            question: id,
            missing: question.result.missing ?? "",
          });
        if (question.result.later)
          this.tell({
            kind: "more",
            question: id,
            place: question.result.later,
          });
        break;
      case "not_covered":
      case "text_only": {
        const said = question.result.text ?? null;
        const notice: Notice =
          question.state === "text_only"
            ? {
                kind: "text_only",
                text,
                said: said ?? "",
                question: id,
                test: question.result.test_model,
              }
            : {
                kind: "not_covered",
                text,
                said,
                reason: question.result.reason,
              };
        const files = question.say.flatMap((line) => line.render?.url ?? []);
        this.whenHeld(
          pending,
          () => this.speak(pending, files, notice),
          notice,
        );
        break;
      }
      case "failed":
        this.finish({ kind: "failed", text, question: id });
        break;
      default:
        this.finish(null);
    }
    if (!this.pending) this.askNext();
  }

  private whenHeld(pending: Pending, run: () => void, notice: Notice) {
    if (this.pending !== pending) return;
    if (pending.late) {
      this.finish(notice);
      this.askNext();
    } else if (pending.held) run();
    else this.after("hold", 50, () => this.whenHeld(pending, run, notice));
  }

  /** Rule 4: the hosts say that the documents do not cover it. Nothing is added to the copy. */
  private speak(pending: Pending, files: string[], notice: Notice) {
    this.stops.patience?.();
    this.dismissStatus();
    // The reason or the text belongs with what the hosts say now, so it comes before any offer.
    this.show(notice);
    const done = () => {
      this.speaking = null;
      this.pending = null;
      this.afterReply(pending);
      this.askNext();
    };
    if (!files.length) return done();
    this.set({ playing: true });
    this.speaking = this.say(files, this.snapshot.rate, done);
  }

  private afterReply(pending: Pending) {
    if (pending.pauseAfter) this.set({ playing: false });
    else this.carryOn();
  }

  /** Ends what the hosts are saying outside the copy. False if they were not. */
  private interrupt(): boolean {
    if (!this.speaking) return false;
    this.speaking.stop();
    this.speaking = null;
    this.pending = null;
    return true;
  }

  /** Replaced in tests. */
  say = (files: string[], rate: number, done: () => void): Speech => {
    const element = new Audio();
    const left = [...files];
    let over = false;
    const finish = () => {
      if (!over) done();
      over = true;
    };
    const next = () => {
      const file = left.shift();
      if (!file) return finish();
      element.src = `/api${file}`;
      element.playbackRate = rate;
      element.play().catch((error: DOMException) => {
        // Pausing while it starts is not a failure.
        if (error.name !== "AbortError") finish();
      });
    };
    element.addEventListener("ended", next);
    next();
    return {
      pause: () => element.pause(),
      play: () => void element.play().catch(finish),
      stop: () => {
        over = true;
        element.pause();
      },
    };
  };

  private lastOf(question: string): string | null {
    const { lines } = this.snapshot.timeline;
    return lines.findLast((line) => line.question === question)?.key ?? null;
  }

  private playAnswer(question: string) {
    const { lines } = this.snapshot.timeline;
    const first = lines.findIndex((line) => line.question === question);
    const line = lines[first];
    if (!line) return this.carryOn();
    this.sound.go(first, line.start);
    this.endAt(question);
    this.start();
  }

  /** A follow-up to a late answer also ends with going back. */
  private endAt(question: string) {
    if (this.returnTo) this.returnTo.end = this.lastOf(question);
    this.setHold(this.returnTo?.end ?? null);
  }

  /** Asked while paused: the rest of the sentence, the answer, and then pause again. */
  private playThrough(question: string) {
    this.setHold(this.lastOf(question));
    if (this.returnTo) this.returnTo.playing = false;
    this.start();
  }

  private offer(question: string, text: string) {
    const { lines } = this.snapshot.timeline;
    const first = lines.findIndex((line) => line.question === question);
    // During another late answer, what counts is where the listener goes back to.
    const back =
      this.returnTo && findPosition(lines, this.returnTo.position)?.index;
    // Still ahead of the listener, so it will be heard in its place.
    if (first > (back ?? this.snapshot.heard.index)) return;
    this.tell({ kind: "ready", text, question });
  }

  /** Rule 6: play a late answer without its bridge, then return to where the listener was. */
  playLate(question: string) {
    if (this.over()) return;
    this.hearOriginal(false);
    const { lines } = this.snapshot.timeline;
    const line = this.line();
    const first = lines.findIndex((l) => l.question === question);
    const start = lines[first];
    this.drop((n) => n.kind === "ready" && n.question === question);
    if (!line || !start) return;
    const { pending } = this;
    const interrupted = this.interrupt();
    // Silent only because an answer was being looked for. That one is offered later.
    const waited = !!pending?.held && !pending.late && !pending.pauseAfter;
    this.goOn();
    const last = lines.findLast(
      (l) => l.question === question && l.origin !== "bridge",
    );
    // From one late answer to another, the place to go back to stays the same.
    this.returnTo = {
      position:
        this.returnTo?.position ?? positionOf(line, this.snapshot.heard.word),
      playing:
        this.returnTo?.playing ??
        (interrupted ? !pending?.pauseAfter : waited || this.snapshot.playing),
      end: last?.key ?? null,
    };
    this.sound.go(first, start.start);
    this.setHold(this.returnTo.end);
    this.start();
    if (interrupted) this.askNext();
  }

  /** To where the script says more, and later back to this word (ASK-009). */
  jump(to: Later) {
    const { lines } = this.snapshot.timeline;
    const line = this.line();
    const place = findPosition(lines, { ...to, word: 0 });
    if (!line || !place || this.over()) return;
    const from = this.returnTo?.position;
    const back = from ?? positionOf(line, this.snapshot.heard.word);
    this.dismiss();
    this.goTo(place.index, place.time);
    this.start();
    this.show({ kind: "back", place: back });
  }

  goBack(to: Position) {
    this.drop((n) => n.kind === "back");
    const place = findPosition(this.snapshot.timeline.lines, to);
    if (!place || this.over()) return;
    this.goTo(place.index, place.time);
    this.start();
  }

  dismiss() {
    this.set({ notice: this.later.shift() ?? null });
  }

  private dismissStatus() {
    const now = this.snapshot.notice;
    if (!now || !NEEDS_ACTION.includes(now.kind)) this.dismiss();
  }

  async cancel() {
    const pending = this.pending;
    if (!pending) return this.dismiss();
    if (this.interrupt()) this.afterReply(pending);
    this.finish(null);
    if (pending.id) {
      const { state } = await this.api
        .cancel(pending.id)
        .catch(() => ({ state: "cancelled" as const }));
      // Too late to cancel: it is in the copy, where it can be removed.
      if (state === "inserted") await this.reload().catch(() => {});
    }
    this.askNext();
  }

  async retry(question: string | null, text: string) {
    if (this.over()) return;
    this.hearOriginal(false);
    const now = this.snapshot.notice;
    const failed = now?.kind === "failed" && now.question === question;
    // The same request, in case the first one did arrive.
    const unsent = failed && now.text === text ? now.unsent : undefined;
    if (failed) this.dismiss();
    if (question)
      this.drop(
        (n) =>
          (n.kind === "failed" || n.kind === "text_only") &&
          n.question === question,
      );
    const again = () => {
      if (question) return this.retryLate(question, text);
      return unsent ? this.sendLate(unsent) : this.ask(text);
    };
    if (!this.pending) return again();
    this.queue.push(() => void again());
    this.status({ kind: "waiting", text });
  }

  private async retryLate(question: string, text: string) {
    const pending = {
      id: question,
      text,
      pauseAfter: false,
      held: true,
      late: true,
    };
    this.pending = pending;
    this.status({ kind: "later", text });
    try {
      await this.api.retry(question);
      this.poll();
    } catch {
      // Cancelled meanwhile, and perhaps something else was asked.
      if (this.pending !== pending) return;
      this.finish({ kind: "failed", text, question });
      this.askNext();
    }
  }

  /** A question from an earlier place. The podcast does not stop for it. */
  private async sendLate(asked: Asked) {
    const pending = {
      id: null,
      text: asked.text,
      pauseAfter: false,
      held: true,
      late: true,
    };
    this.pending = pending;
    this.status({ kind: "later", text: asked.text });
    await this.submit(pending, asked);
  }

  private finish(notice: Notice | null) {
    const pending = this.pending;
    this.pending = null;
    this.stops.patience?.();
    this.stops.poll?.();
    this.stops.hold?.();
    this.dismissStatus();
    if (notice) this.tell(notice);
    if (!pending || pending.late) return;
    if (!pending.held) this.setHold(this.returnTo?.end ?? null);
    else if (!pending.pauseAfter) this.carryOn();
  }

  private askNext() {
    if (this.pending) return;
    const next = this.queue.shift();
    next?.();
  }

  // --- The listener's copy ---------------------------------------------------------------------

  async remove(question: string, followups = false): Promise<void> {
    const { version } = this.snapshot.playlist;
    try {
      await this.api.remove(question, version, followups);
      this.drop((n) => n.kind === "remove");
    } catch (error) {
      if (!(error instanceof ApiError)) throw error;
      if (error.code === "has_followups") {
        const count = Number(error.detail.count);
        this.show({ kind: "remove", question, followups: count });
        return;
      }
      if (error.code === "stale_branch") {
        await this.reload();
        return this.remove(question, followups);
      }
      if (error.code !== "not_allowed") {
        this.show({ kind: "trouble" });
        return;
      }
    }
    await this.reload();
  }

  /** Loads the copy again, for example after a change of voices. The place stays at the same word. */
  async refresh(): Promise<void> {
    if (!this.over()) await this.reload();
  }

  private async reload(onlyIfNew = false) {
    const load = ++this.loads;
    let playlist: Playlist;
    try {
      playlist = await this.api.playlist(this.snapshot.playlist.branch_id);
    } catch (error) {
      this.checkAccess(error);
      throw error;
    }
    // Two loads can overlap, and the older one can come last.
    // New audio does not change the version, so the loads are numbered too.
    if (this.over() || load < this.loaded) return;
    if (playlist.version < this.snapshot.playlist.version) return;
    this.loaded = load;
    // Laying the same lines again would move the page under somebody who reads.
    if (onlyIfNew && unsigned(playlist) === unsigned(this.snapshot.playlist))
      return;
    this.lay(playlist, this.snapshot.original);
    // An answer that was removed can no longer be played.
    this.drop(
      (n) =>
        (n.kind === "ready" || n.kind === "part" || n.kind === "more") &&
        !playlist.items.some((item) => item.question_id === n.question),
    );
  }

  /** New lines, with the listener at the same word, or at the first line after it that is there. */
  private lay(playlist: Playlist, original: boolean) {
    const now = this.snapshot;
    const { lines } = now.timeline;
    const { heard, ended } = now;
    let timeline = buildTimeline(playlist, original);
    const { index, same } = carryOver(lines, heard.index, timeline.lines);
    // The part that is playing finishes in its old voice. When paused, the new one starts here.
    this.finishing =
      same && this.sound.playing
        ? partToFinish(lines, heard.index, timeline.lines, index)
        : [];
    if (this.finishing.length)
      timeline = buildTimeline(playlist, original, this.finishing);
    const line = timeline.lines[index];
    const moved = same && line?.file !== lines[heard.index]?.file;
    const back = this.returnTo;
    const from = back && findPosition(lines, back.position);
    if (back && from) {
      // The place to go back to can itself be in an answer that is gone.
      const to = carryOver(lines, from.index, timeline.lines);
      const there = timeline.lines[to.index];
      if (!to.same && there) back.position = positionOf(there, 0);
    }
    this.set({ playlist, timeline, original });
    this.considerOffer();
    this.sound.setLines(timeline.lines, index, same && !moved);
    if (moved && line) {
      // The same word, in a file with other times. For example in another voice.
      const place = findPosition(timeline.lines, positionOf(line, heard.word));
      if (place) this.sound.go(place.index, place.time);
    }
    if (ended && same) this.set({ ended });
    this.forgetFailure();
    this.applyHold();
  }

  /** The listener is in another file now, so what failed no longer matters. */
  private forgetFailure() {
    const other = this.line()?.file !== this.broken?.file;
    if (other && this.snapshot.problem === "failed") this.tellProblem(null);
  }

  /** An audio address ran out, or a file did not load. Try once more, with new addresses. */
  private async recover(wasPlaying: boolean) {
    if (this.over()) return this.rest();
    if (this.recovering) {
      this.recovering.play ||= wasPlaying;
      return;
    }
    const { time } = this.snapshot.heard;
    const file = this.line()?.file ?? "";
    const { broken } = this;
    if (broken?.file === file && Math.abs(broken.time - time) < 1) {
      this.rest();
      this.tellProblem("failed");
      this.save();
      return;
    }
    this.broken = { file, time };
    const now = { play: wasPlaying };
    this.recovering = now;
    if (wasPlaying) {
      this.set({ playing: true });
      this.tellProblem("waiting");
    }
    // If this fails, the old address may still work. The question service can be down by itself.
    await this.reload().catch(() => {});
    this.recovering = null;
    if (this.over()) return this.rest();
    const { heard } = this.snapshot;
    this.sound.go(heard.index, heard.time);
    this.applyHold();
    if (now.play) this.start();
  }

  private checkAccess(error: unknown) {
    const refused =
      error instanceof ApiError && [401, 403, 404].includes(error.status);
    if (!refused || this.over()) return;
    // The line that is playing ends first (ES-01 section 9).
    this.unfollow();
    Object.values(this.stops).forEach((stop) => stop());
    this.pending = null;
    this.returnTo = null;
    this.queue = [];
    this.later = [];
    this.set({ notice: null, problem: "removed" });
    if (this.sound.playing) this.setHold(this.line()?.key ?? null);
    else if (!this.speaking) this.rest();
  }

  // --- Keeping the place -----------------------------------------------------------------------

  /** Starts playback from the word this device last saved. */
  resume() {
    this.set({ offer: null });
    this.play();
  }

  /** Moves to the place saved on the other device, then plays. */
  continueOther() {
    const offer = this.snapshot.offer;
    if (offer?.kind !== "other_device") return;
    const place = findPosition(this.snapshot.timeline.lines, offer.position);
    this.set({ offer: null });
    if (place) this.goTo(place.index, place.time);
    this.play();
  }

  /** Keeps this device's place and hides the other-device offer. */
  stayHere() {
    if (this.snapshot.offer?.kind === "other_device") this.set({ offer: null });
  }

  save() {
    const line = this.line();
    if (!line || this.over()) return;
    const { playlist, timeline, heard } = this.snapshot;
    // During a late answer, the place to keep is where the listener goes back to.
    const back = this.returnTo?.position;
    const at = back && findPosition(timeline.lines, back);
    const from = at && timeline.lines[at.index];
    const time = from ? from.at + at.time - from.start : this.time();
    const share = timeline.total ? time / timeline.total : 0;
    void this.api
      .saveProgress(playlist.branch_id, {
        position: back ?? positionOf(line, heard.word),
        percent: this.snapshot.ended ? 100 : Math.round(share * 100),
        device_id: this.device,
      })
      .catch((error: unknown) => this.checkAccess(error));
  }

  private saveSoon() {
    this.after("save", SAVE_MS, () => {
      if (!this.snapshot.playing) return;
      this.save();
      this.saveSoon();
    });
  }

  private after(name: string, ms: number, run: () => void | Promise<void>) {
    this.stops[name]?.();
    this.stops[name] = this.clock.after(ms, () => void run());
  }

  close() {
    this.save();
    this.closed = true;
    this.unfollow();
    Object.values(this.stops).forEach((stop) => stop());
    this.speaking?.stop();
    this.sound.close();
  }
}
