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
  | { kind: "text_only"; text: string; said: string; question: string }
  | { kind: "failed"; text: string; question: string | null }
  | { kind: "remove"; question: string; followups: number }
  | { kind: "blocked" }
  | { kind: "trouble" };

export type Snapshot = {
  playlist: Playlist;
  timeline: Timeline;
  heard: Heard;
  playing: boolean;
  ended: boolean;
  rate: number;
  notice: Notice | null;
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
};

type Asked = { text: string; anchor: Position; request: string };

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
  private queue: Asked[] = [];
  private unsent: Asked | null = null;
  /** The key of the line to stop after. It outlives a new playlist, unlike a number. */
  private hold: string | null = null;
  /** Where to go back to after a late answer, and whether it was playing there. */
  private returnTo: { position: Position; playing: boolean } | null = null;
  private stops: Record<string, () => void> = {};
  private speaking: Speech | null = null;
  private closed = false;
  private unfollow: () => void;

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
    };
    sound.onMove = (heard) =>
      this.set({ heard, playing: sound.playing, ended: false });
    sound.onHeld = () => this.held();
    sound.onEnd = () => {
      this.set({ playing: false, ended: true });
      this.save();
    };
    sound.onTrouble = (kind, wasPlaying) => {
      if (kind === "blocked") this.set({ playing: false, notice: { kind } });
      else void this.recover(wasPlaying);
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
    this.pending = { id, text, pauseAfter: false, held: true, late: true };
    this.set({ notice: { kind: "later", text } });
    this.poll();
  }

  /** The copy has a new version. Changes made here are loaded where they are made. */
  private changed(version: number) {
    if (this.pending || version <= this.snapshot.playlist.version) return;
    // Playback goes on with what is loaded if this fails (PLY-005).
    this.reload().catch(() => {});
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

  private line(): Line | undefined {
    return this.snapshot.timeline.lines[this.snapshot.heard.index];
  }

  // --- Play controls ---------------------------------------------------------------------------

  play() {
    if (this.speaking) {
      this.speaking.play();
      this.set({ playing: true });
      return;
    }
    if (this.snapshot.ended) this.sound.go(0, 0);
    // Rule 2: playing while an answer is being prepared makes it a late answer.
    if (this.pending?.held) this.goOn();
    this.start();
  }

  private start() {
    this.sound.play();
    this.set({ playing: true, ended: false });
    this.saveSoon();
  }

  pause() {
    if (this.speaking) this.speaking.pause();
    else this.sound.pause();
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
    const { playing } = this.snapshot;
    const interrupted = this.interrupt();
    this.goOn();
    this.returnTo = null;
    this.setHold(null);
    this.sound.go(index, time);
    if (interrupted && playing) this.start();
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
    if (this.hold !== null && index < this.snapshot.heard.index) {
      // The place to stop has gone by, or was removed.
      this.hold = null;
      this.returnTo = null;
      this.sound.stopAfter(null);
      this.goOn();
    }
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
    const line = this.line();
    if (!words || !line) return;
    const anchor = positionOf(line, this.snapshot.heard.word);
    const asked = { text: words, anchor, request: this.clock.newId() };
    if (this.pending) {
      // Rule 8: one question at a time. It keeps the place where it was asked.
      this.queue.push(asked);
      this.set({ notice: { kind: "waiting", text: words } });
      return;
    }
    const wasPlaying = this.snapshot.playing;
    this.pending = {
      id: null,
      text: words,
      pauseAfter: !wasPlaying,
      held: !wasPlaying,
      late: false,
    };
    this.set({
      notice: { kind: wasPlaying ? "next" : "checking", text: words },
    });
    if (wasPlaying) this.setHold(this.holdAt());
    await this.submit(this.pending, asked);
  }

  private async submit(pending: Pending, asked: Asked) {
    try {
      pending.id = await this.send(asked);
      // Cancelled while it was being sent.
      if (this.pending !== pending) void this.api.cancel(pending.id);
      else this.poll();
    } catch {
      if (this.pending !== pending) return;
      this.unsent = asked;
      this.finish({ kind: "failed", text: asked.text, question: null });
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

  private async send({ text, anchor, request }: Asked): Promise<string> {
    // The same request ID each time, so sending twice never asks twice.
    for (let tries = 0; ; tries++) {
      const { branch_id, version } = this.snapshot.playlist;
      const body = {
        request_id: request,
        branch_version: version,
        text,
        anchor,
      };
      try {
        return await this.api.ask(branch_id, body);
      } catch (error) {
        const stale =
          error instanceof ApiError && error.code === "stale_branch";
        const lost = error instanceof ApiError && error.status === 0;
        if (tries >= 2 || !(stale || lost)) throw error;
        if (stale) await this.reload();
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
        this.poll(again);
        return;
      }
      if (this.pending !== pending) return;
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
    const back = this.returnTo;
    this.returnTo = null;
    const { lines } = this.snapshot.timeline;
    const place = back && findPosition(lines, back.position);
    if (place) this.sound.go(place.index, place.time);
    if (back && !back.playing) this.set({ playing: false });
    else this.start();
  }

  /** Stops waiting. The answer is offered when it comes (PLY-012). */
  private goOn() {
    const pending = this.pending;
    if (!pending || pending.late) return;
    pending.late = true;
    this.stops.patience?.();
    this.setHold(null);
    this.set({ notice: { kind: "later", text: pending.text } });
  }

  private answered(pending: Pending, question: Question) {
    const id = question.question_id;
    const { text } = pending;
    switch (question.state) {
      case "inserted":
        this.pending = null;
        this.stops.patience?.();
        this.set({ notice: null });
        if (pending.late) this.offer(id, text);
        else if (pending.pauseAfter) this.playThrough(id);
        else if (pending.held) this.playAnswer(id);
        // Otherwise it follows the sentence that is still playing.
        else this.setHold(this.returnTo ? this.lastOf(id) : null);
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
    this.set({ notice });
    const done = () => {
      this.speaking = null;
      this.pending = null;
      if (pending.pauseAfter) this.set({ playing: false });
      else this.carryOn();
      this.askNext();
    };
    if (!files.length) return done();
    this.set({ playing: true });
    this.speaking = this.say(files, this.snapshot.rate, done);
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
    // A follow-up to a late answer also ends with going back.
    this.setHold(this.returnTo ? this.lastOf(question) : null);
    this.start();
  }

  /** Asked while paused: the rest of the sentence, the answer, and then pause again. */
  private playThrough(question: string) {
    this.setHold(this.lastOf(question));
    this.start();
  }

  private offer(question: string, text: string) {
    const { lines } = this.snapshot.timeline;
    const first = lines.findIndex((line) => line.question === question);
    // Still ahead of the listener, so it will be heard in its place.
    if (first > this.snapshot.heard.index) return;
    this.set({ notice: { kind: "ready", text, question } });
  }

  /** Rule 6: play a late answer without its bridge, then return to where the listener was. */
  playLate(question: string) {
    const { lines } = this.snapshot.timeline;
    const line = this.line();
    const first = lines.findIndex((l) => l.question === question);
    const start = lines[first];
    this.set({ notice: null });
    if (!line || !start) return;
    this.returnTo = {
      position: positionOf(line, this.snapshot.heard.word),
      playing: this.snapshot.playing,
    };
    this.sound.go(first, start.start);
    const last = lines.findLast(
      (l) => l.question === question && l.origin !== "bridge",
    );
    this.setHold(last?.key ?? null);
    this.start();
  }

  dismiss() {
    this.set({ notice: null });
  }

  async cancel() {
    const pending = this.pending;
    if (!pending) return this.dismiss();
    this.interrupt();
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
    if (this.pending) return;
    if (!question) {
      const asked = this.unsent;
      this.unsent = null;
      if (!asked) return this.ask(text);
      // The same request, in case the first one did arrive.
      return this.sendLate(asked);
    }
    this.pending = {
      id: question,
      text,
      pauseAfter: false,
      held: true,
      late: true,
    };
    this.set({ notice: { kind: "later", text } });
    try {
      await this.api.retry(question);
      this.poll();
    } catch {
      this.finish({ kind: "failed", text, question });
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
    this.set({ notice: { kind: "later", text: asked.text } });
    await this.submit(pending, asked);
  }

  private finish(notice: Notice | null) {
    const pending = this.pending;
    this.pending = null;
    this.stops.patience?.();
    this.stops.poll?.();
    this.stops.hold?.();
    this.set({ notice });
    if (!pending || pending.late) return;
    if (!pending.held) this.setHold(null);
    else if (!pending.pauseAfter) this.carryOn();
  }

  private askNext() {
    if (this.pending) return;
    const next = this.queue.shift();
    if (next) void this.sendLate(next);
  }

  // --- The listener's copy ---------------------------------------------------------------------

  async remove(question: string, followups = false): Promise<void> {
    const { version } = this.snapshot.playlist;
    try {
      await this.api.remove(question, version, followups);
      this.set({ notice: null });
    } catch (error) {
      if (!(error instanceof ApiError)) throw error;
      if (error.code === "has_followups") {
        const count = Number(error.detail.count);
        this.set({ notice: { kind: "remove", question, followups: count } });
        return;
      }
      if (error.code === "stale_branch") {
        await this.reload();
        return this.remove(question, followups);
      }
      if (error.code !== "not_allowed") {
        this.set({ notice: { kind: "trouble" } });
        return;
      }
    }
    await this.reload();
  }

  private async reload() {
    const playlist = await this.api.playlist(this.snapshot.playlist.branch_id);
    if (this.closed) return;
    const before = this.snapshot.timeline.lines;
    const timeline = buildTimeline(playlist);
    const { index, same } = carryOver(
      before,
      this.snapshot.heard.index,
      timeline.lines,
    );
    this.set({ playlist, timeline });
    this.sound.setLines(timeline.lines, index, same);
    this.applyHold();
  }

  /** An audio address ran out, or a file did not load. Try once with new addresses. */
  private async recover(wasPlaying: boolean) {
    if (this.stops.recovering) {
      this.set({ playing: false, notice: { kind: "trouble" } });
      return;
    }
    this.after("recovering", 5000, () => {
      delete this.stops.recovering;
    });
    const { time } = this.snapshot.heard;
    try {
      await this.reload();
    } catch {
      this.set({ playing: false, notice: { kind: "trouble" } });
      return;
    }
    this.sound.go(this.snapshot.heard.index, time);
    this.applyHold();
    if (wasPlaying) this.start();
  }

  // --- Keeping the place -----------------------------------------------------------------------

  save() {
    const line = this.line();
    if (!line || this.closed) return;
    const { playlist, timeline, heard } = this.snapshot;
    const share = timeline.total ? this.time() / timeline.total : 0;
    void this.api
      .saveProgress(playlist.branch_id, {
        position: positionOf(line, heard.word),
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
