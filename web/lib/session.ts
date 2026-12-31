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
import type { Playlist, Position, Question } from "./types";

/** How long a listener waits for an answer before the podcast goes on. */
export const PATIENCE_MS = 8000;
const POLL_MS = 300;
const LONGEST_POLL_MS = 5000;
const SAVE_MS = 10_000;

export type Notice =
  // Sent, and the host is finishing a sentence.
  | { kind: "next"; text: string }
  | { kind: "checking"; text: string }
  // The podcast went on. The answer will be offered.
  | { kind: "later"; text: string }
  | { kind: "ready"; text: string; question: string }
  | { kind: "waiting"; text: string }
  | { kind: "not_covered"; text: string; said: string | null }
  | { kind: "part_covered"; text: string; said: string }
  | { kind: "text_only"; text: string; said: string; question: string }
  // "unsent" is there if the server never got the question.
  | {
      kind: "failed";
      text: string;
      question: string | null;
      unsent?: Asked;
    }
  | { kind: "remove"; question: string; followups: number }
  | { kind: "blocked" }
  | { kind: "trouble" };

/** These wait for the listener. A message about progress must not push them away. */
const NEEDS_ACTION: Notice["kind"][] = [
  "ready",
  "not_covered",
  "part_covered",
  "text_only",
  "failed",
  "remove",
];

export type Snapshot = {
  playlist: Playlist;
  timeline: Timeline;
  heard: Heard;
  playing: boolean;
  ended: boolean;
  rate: number;
  notice: Notice | null;
  /** Talk was pressed. Audio is stopped until the question is sent or cancelled. */
  capturing: boolean;
  /** Talk was used. The next question is spoken, even after Stop. */
  spoken: boolean;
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
  // Talk was used. The answer is inserted before the interrupted sentence.
  spoken: boolean;
  // The sentence that talk interrupted, so cancel can return to its start.
  interrupted: string | null;
};

type Asked = {
  text: string;
  anchor: Position;
  request: string;
  input: "text" | "voice";
};

/** Where talk paused, so cancel or a spoken question can return there. */
type Capture = {
  playing: boolean;
  key: string;
  start: number;
};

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
  /** Counts what the listener does, to notice if something was done during a load. */
  private acts = 0;
  private later: Notice[] = [];
  private stops: Record<string, () => void> = {};
  private speaking: Speech | null = null;
  private closed = false;
  private unfollow: () => void;
  /** Talk paused here. Kept after Stop until the question is sent or cancelled. */
  private capture: Capture | null = null;

  constructor(
    private api: Api,
    private sound: Sound,
    playlist: Playlist,
    private device: string,
    start: Position | null = null,
    private clock: Clock = realClock,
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
      capturing: false,
      spoken: false,
    };
    sound.onMove = (heard) => {
      // New lines can move the place in the list without playing anything.
      const ended = this.snapshot.ended && !sound.playing;
      this.set({ heard, playing: sound.playing, ended });
    };
    sound.onHeld = () => this.held();
    sound.onEnd = () => {
      this.set({ playing: false, ended: true });
      this.save();
    };
    sound.onTrouble = (kind, wasPlaying) => {
      if (kind === "blocked") {
        this.set({ playing: false });
        this.show({ kind });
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
    this.unfollow = api.follow(
      playlist.branch_id,
      playlist.version,
      (version) => this.changed(version),
    );
  }

  /** Waits for an answer without stopping the podcast. */
  private expect(id: string, text: string) {
    this.pending = {
      id,
      text,
      pauseAfter: false,
      held: true,
      late: true,
      spoken: false,
      interrupted: null,
    };
    this.set({ notice: { kind: "later", text } });
    this.poll();
  }

  /** The copy has a new version. Changes made here are loaded where they are made. */
  private changed(version: number) {
    this.wanted = Math.max(this.wanted, version);
    void this.catchUp();
  }

  /** Loads until the copy is as new as the newest version heard of. */
  private async catchUp(wait = 500) {
    if (this.closed || this.snapshot.playlist.version >= this.wanted) return;
    // Playback goes on with what is loaded if this fails (PLY-005).
    await this.reload().catch(() => {});
    if (this.closed || this.snapshot.playlist.version >= this.wanted) return;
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

  private line(): Line | undefined {
    return this.snapshot.timeline.lines[this.snapshot.heard.index];
  }

  // --- Play controls ---------------------------------------------------------------------------

  play() {
    this.acts++;
    // Talk keeps the audio stopped (PLY-009).
    if (this.capture) return;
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
    this.sound.play();
    this.set({ playing: true, ended: false });
    this.saveSoon();
  }

  pause() {
    this.acts++;
    if (this.capture) return;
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
    this.set({ playing: false });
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
    this.acts++;
    const resume = this.capture?.playing ?? false;
    this.dropCapture();
    const { playing, ended } = this.snapshot;
    // Silent only because an answer was being looked for. Seeking ends that wait (rule 2).
    const { pending } = this;
    const waited = pending?.held && !pending.late && !pending.pauseAfter;
    const interrupted = this.interrupt();
    this.goOn();
    this.returnTo = null;
    this.setHold(null);
    this.sound.go(index, time);
    this.set({ ended: false });
    if (waited || ended || resume || (interrupted && playing)) this.start();
    this.save();
    if (interrupted) this.askNext();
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

  async ask(text: string) {
    const words = text.trim();
    const spoken = !!this.capture;
    if (spoken) this.rewindCapture();
    const line = this.line();
    if (!words || !line) return;
    const asked = {
      text: words,
      anchor: positionOf(line, spoken ? 0 : this.snapshot.heard.word),
      request: this.clock.newId(),
      input: spoken ? ("voice" as const) : ("text" as const),
    };
    const interrupted = this.capture?.key ?? null;
    const wasPlaying = spoken
      ? (this.capture?.playing ?? false)
      : this.snapshot.playing;
    this.dropCapture();
    if (this.pending) {
      // Rule 8: one question at a time. It keeps the place where it was asked.
      this.queue.push(() => void this.sendLate(asked));
      this.status({ kind: "waiting", text: words });
      return;
    }
    this.pending = {
      id: null,
      text: words,
      pauseAfter: !wasPlaying,
      held: spoken || !wasPlaying,
      late: false,
      spoken,
      interrupted,
    };
    const now = this.snapshot.notice;
    if (now?.kind === "ready") this.later.unshift(now);
    this.set({
      notice: {
        kind: wasPlaying && !spoken ? "next" : "checking",
        text: words,
      },
    });
    if (wasPlaying && !spoken) this.setHold(this.holdAt());
    this.save();
    await this.submit(this.pending, asked);
  }

  /** Talk pauses at once (PLY-009). Tap again, or Stop, to finish talking. */
  talk() {
    this.acts++;
    if (this.capture && this.snapshot.capturing) {
      this.stopTalk();
      return;
    }
    if (this.capture || this.pending) return;
    const line = this.line();
    if (!line) return;
    this.capture = {
      playing: this.snapshot.playing,
      key: line.key,
      start: line.start,
    };
    if (this.speaking) this.speaking.pause();
    else this.sound.pause();
    this.set({ playing: false, capturing: true, spoken: true });
    this.save();
  }

  /** Done talking. The question is typed next; phase 1 has no speech recognition. */
  stopTalk() {
    if (!this.capture) return;
    this.set({ capturing: false, spoken: true, playing: false });
  }

  private dropCapture() {
    if (!this.capture && !this.snapshot.capturing && !this.snapshot.spoken)
      return;
    this.capture = null;
    this.set({ capturing: false, spoken: false });
  }

  /** Puts the interrupted sentence back at its first word. */
  private rewindCapture() {
    const capture = this.capture;
    if (!capture) return;
    const { lines } = this.snapshot.timeline;
    const index = lines.findIndex((line) => line.key === capture.key);
    const line = lines[index];
    if (line) this.sound.go(index, line.start);
  }

  /** Leaves talk without sending. Resume at the start of the interrupted sentence. */
  private cancelTalk() {
    const capture = this.capture;
    if (!capture) return;
    this.rewindCapture();
    this.dropCapture();
    if (capture.playing) this.start();
    else this.set({ playing: false });
  }

  private async submit(pending: Pending, asked: Asked) {
    try {
      pending.id = await this.send(asked);
      // Cancelled while it was being sent.
      if (this.pending !== pending) void this.api.cancel(pending.id);
      else this.poll();
    } catch {
      if (this.pending !== pending) return;
      const { text } = asked;
      this.finish({ kind: "failed", text, question: null, unsent: asked });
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
        input: asked.input,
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
        if (!this.closed) this.poll(again);
        return;
      }
      if (this.closed || this.pending !== pending) return;
      if (question.state === "captured" || question.state === "preparing")
        this.poll();
      else this.answered(pending, question);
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
      this.after("patience", PATIENCE_MS, () => {
        if (this.pending !== pending || pending.late) return;
        this.goOn();
        this.carryOn();
      });
      return;
    }
    this.set({ playing: false });
    if (this.returnTo) this.carryOn();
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
    if (back && !back.playing) this.set({ playing: false });
    else this.start();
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
        else if (pending.spoken) this.playSpoken(id, pending);
        else if (pending.pauseAfter) this.playThrough(id);
        else if (pending.held) this.playAnswer(id);
        // Otherwise it follows the sentence that is still playing.
        else this.endAt(id);
        if (question.result.coverage === "part")
          this.tell({
            kind: "part_covered",
            text,
            said: question.result.text ?? "",
          });
        break;
      case "not_covered":
      case "text_only": {
        const said = question.result.text ?? null;
        const notice: Notice =
          question.state === "text_only"
            ? { kind: "text_only", text, said: said ?? "", question: id }
            : { kind: "not_covered", text, said };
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

  /** Spoken: the answer sits before the interrupted sentence, which then plays in full. */
  private playSpoken(question: string, pending: Pending) {
    this.playAnswer(question);
    if (pending.pauseAfter && pending.interrupted)
      this.setHold(pending.interrupted);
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
    this.acts++;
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

  dismiss() {
    this.set({ notice: this.later.shift() ?? null });
  }

  private dismissStatus() {
    const now = this.snapshot.notice;
    if (!now || !NEEDS_ACTION.includes(now.kind)) this.dismiss();
  }

  async cancel() {
    if (this.capture) return this.cancelTalk();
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
      spoken: false,
      interrupted: null,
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
      spoken: asked.input === "voice",
      interrupted: null,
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
    if (pending.spoken) {
      const { lines } = this.snapshot.timeline;
      const index = lines.findIndex((line) => line.key === pending.interrupted);
      const line = lines[index];
      if (line) this.sound.go(index, line.start);
      if (!pending.pauseAfter) this.start();
      else this.set({ playing: false });
      return;
    }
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

  private async reload() {
    const playlist = await this.api.playlist(this.snapshot.playlist.branch_id);
    const now = this.snapshot;
    // Two loads can overlap, and the older one can come last.
    if (this.closed || playlist.version < now.playlist.version) return;
    const { lines } = now.timeline;
    const { heard, ended } = now;
    const timeline = buildTimeline(playlist);
    const { index, same } = carryOver(lines, heard.index, timeline.lines);
    const line = timeline.lines[index];
    const moved = same && line?.file !== lines[heard.index]?.file;
    this.set({ playlist, timeline });
    this.sound.setLines(timeline.lines, index, same && !moved);
    if (moved && line) {
      // The same word, in a file with other times. For example in another voice.
      const place = findPosition(timeline.lines, positionOf(line, heard.word));
      if (place) this.sound.go(place.index, place.time);
    }
    if (ended && same) this.set({ ended });
    // An answer that was removed can no longer be played.
    this.drop(
      (n) =>
        n.kind === "ready" &&
        !timeline.lines.some((line) => line.question === n.question),
    );
    this.applyHold();
  }

  /** An audio address ran out, or a file did not load. Try once with new addresses. */
  private async recover(wasPlaying: boolean) {
    if (this.stops.recovering) {
      this.set({ playing: false });
      this.show({ kind: "trouble" });
      return;
    }
    this.after("recovering", 5000, () => {
      delete this.stops.recovering;
    });
    const { acts } = this;
    try {
      await this.reload();
    } catch {
      this.set({ playing: false });
      this.show({ kind: "trouble" });
      return;
    }
    if (this.closed) return;
    const { heard, playing } = this.snapshot;
    this.sound.go(heard.index, heard.time);
    this.applyHold();
    // The listener may have paused or moved while it loaded.
    if (acts === this.acts ? wasPlaying : playing) this.start();
  }

  // --- Keeping the place -----------------------------------------------------------------------

  save() {
    const line = this.line();
    if (!line || this.closed) return;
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
      .catch(() => {});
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
