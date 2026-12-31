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
  held: boolean;
  late: boolean;
};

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
  private queue: string[] = [];
  private returnTo: Position | null = null;
  private stops: Record<string, () => void> = {};
  private speaking: (() => void) | null = null;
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
    sound.onTrouble = (kind) => {
      if (kind === "blocked") this.set({ playing: false, notice: { kind } });
      else void this.recover();
    };
    const place = start ? findPosition(timeline.lines, start) : null;
    sound.setLines(timeline.lines, place?.index ?? 0, false);
    if (place) sound.go(place.index, place.time);
    this.unfollow = api.follow(
      playlist.branch_id,
      playlist.version,
      (version) => this.changed(version),
    );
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
    if (this.speaking) this.speaking();
    if (this.snapshot.ended) this.sound.go(0, 0);
    // Rule 2: playing while an answer is being prepared makes it a late answer.
    this.goOn();
    this.sound.play();
    this.set({ playing: true, ended: false });
    this.saveSoon();
  }

  pause() {
    this.sound.pause();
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
    if (this.speaking) this.speaking();
    this.goOn();
    this.returnTo = null;
    this.sound.go(index, time);
    this.save();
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
    if (!words) return;
    if (this.pending) {
      // Rule 8: one question at a time.
      this.queue.push(words);
      this.set({ notice: { kind: "waiting", text: words } });
      return;
    }
    const line = this.line();
    if (!line) return;
    const wasPlaying = this.snapshot.playing;
    const pending: Pending = {
      id: null,
      text: words,
      pauseAfter: !wasPlaying,
      held: !wasPlaying,
      late: false,
    };
    this.pending = pending;
    if (wasPlaying) this.sound.stopAfter(this.holdAt());
    this.set({
      notice: { kind: wasPlaying ? "next" : "checking", text: words },
    });
    if (!wasPlaying) this.waitForAnswer();
    const anchor = positionOf(line, this.snapshot.heard.word);
    try {
      pending.id = await this.send(words, anchor);
      // Cancelled while it was being sent.
      if (this.pending !== pending) void this.api.cancel(pending.id);
      else this.poll();
    } catch {
      if (this.pending !== pending) return;
      this.finish({ kind: "failed", text: words, question: null });
    }
  }

  /** The line to stop after: this one, or the end of the answer that is playing (rule 7). */
  private holdAt(): number {
    const { lines } = this.snapshot.timeline;
    const { index } = this.snapshot.heard;
    const question = lines[index]?.question;
    if (!question) return index;
    let last = index;
    while (
      lines[last + 1]?.question === question &&
      lines[last + 1]?.origin !== "bridge"
    )
      last++;
    return last;
  }

  private async send(text: string, anchor: Position): Promise<string> {
    // The same request ID each time, so sending twice never asks twice.
    const request = this.clock.newId();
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

  private poll() {
    this.after("poll", POLL_MS, async () => {
      const pending = this.pending;
      if (!pending?.id) return;
      let question: Question;
      try {
        question = await this.api.question(pending.id);
      } catch {
        this.poll();
        return;
      }
      if (this.pending !== pending) return;
      if (question.state === "captured" || question.state === "preparing")
        this.poll();
      else await this.answered(pending, question);
    });
  }

  /** The line it had to finish has ended, or a detour is over. */
  private held() {
    if (this.pending && !this.pending.held) {
      this.pending.held = true;
      this.set({
        playing: false,
        notice: { kind: "checking", text: this.pending.text },
      });
      this.waitForAnswer();
      return;
    }
    this.set({ playing: false });
    if (this.returnTo) {
      const place = findPosition(this.snapshot.timeline.lines, this.returnTo);
      this.returnTo = null;
      if (place) {
        this.sound.go(place.index, place.time);
        this.sound.play();
        this.set({ playing: true });
      }
    }
  }

  private waitForAnswer() {
    this.after("patience", PATIENCE_MS, () => {
      const pending = this.pending;
      if (!pending || pending.late) return;
      const goOn = !pending.pauseAfter;
      this.goOn();
      if (goOn) {
        this.sound.play();
        this.set({ playing: true });
      }
    });
  }

  /** Stops waiting. The answer is offered when it comes (PLY-012). */
  private goOn() {
    const pending = this.pending;
    if (!pending || pending.late) return;
    pending.late = true;
    this.stops.patience?.();
    this.sound.stopAfter(null);
    this.set({ notice: { kind: "later", text: pending.text } });
  }

  private async answered(pending: Pending, question: Question) {
    const id = question.question_id;
    const { text } = pending;
    switch (question.state) {
      case "inserted": {
        // Read before the reload, which may take a moment.
        await this.reload();
        if (this.pending !== pending) return;
        this.pending = null;
        this.stops.patience?.();
        if (pending.late) {
          this.set({ notice: { kind: "ready", text, question: id } });
        } else {
          this.set({ notice: null });
          this.sound.stopAfter(null);
          if (pending.held) this.playAnswer(id, pending.pauseAfter);
        }
        break;
      }
      case "not_covered":
      case "text_only": {
        const said = question.result.text ?? null;
        const notice: Notice =
          question.state === "text_only"
            ? { kind: "text_only", text, said: said ?? "", question: id }
            : { kind: "not_covered", text, said };
        const files = question.say.flatMap((line) => line.render?.url ?? []);
        if (pending.late) this.finish(notice);
        else this.afterHold(pending, () => this.speak(pending, files, notice));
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

  private afterHold(pending: Pending, run: () => void) {
    if (pending.held) run();
    else
      this.after("hold", 50, () => {
        if (this.pending === pending) this.afterHold(pending, run);
      });
  }

  /** Rule 4: the hosts say that the documents do not cover it. Nothing is added to the copy. */
  private speak(pending: Pending, files: string[], notice: Notice) {
    this.stops.patience?.();
    this.set({ notice });
    const done = () => {
      this.speaking = null;
      this.pending = null;
      if (!pending.pauseAfter) {
        this.sound.play();
        this.set({ playing: true });
      }
      this.askNext();
    };
    if (!files.length) return done();
    const stop = this.playFiles(files, this.snapshot.rate, () => {
      if (this.speaking) done();
    });
    this.speaking = () => {
      stop();
      this.speaking = null;
      this.pending = null;
    };
  }

  /** Replaced in tests. */
  playFiles = (
    files: string[],
    rate: number,
    done: () => void,
  ): (() => void) => {
    const element = new Audio();
    let left = [...files];
    const next = () => {
      const file = left.shift();
      if (!file) return done();
      element.src = `/api${file}`;
      element.playbackRate = rate;
      element.play().catch(() => done());
    };
    element.addEventListener("ended", next);
    next();
    return () => {
      left = [];
      element.pause();
    };
  };

  private playAnswer(question: string, pauseAfter: boolean) {
    const { lines } = this.snapshot.timeline;
    const first = lines.findIndex((line) => line.question === question);
    const line = lines[first];
    if (!line) return;
    this.sound.go(first, line.start);
    if (pauseAfter) {
      const last = lines.findLastIndex((l) => l.question === question);
      this.sound.stopAfter(last);
    }
    this.sound.play();
    this.set({ playing: true, ended: false });
  }

  /** Rule 6: play a late answer without its bridge, then return to where the listener was. */
  playLate(question: string) {
    const { lines } = this.snapshot.timeline;
    const line = this.line();
    if (line) this.returnTo = positionOf(line, this.snapshot.heard.word);
    this.set({ notice: null });
    const first = lines.findIndex((l) => l.question === question);
    const start = lines[first];
    if (!start) return;
    this.sound.go(first, start.start);
    this.sound.stopAfter(
      lines.findLastIndex(
        (l) => l.question === question && l.origin !== "bridge",
      ),
    );
    this.sound.play();
    this.set({ playing: true, ended: false });
  }

  dismiss() {
    this.set({ notice: null });
  }

  async cancel() {
    const pending = this.pending;
    if (!pending) return this.dismiss();
    const resume = pending.held && !pending.pauseAfter && !pending.late;
    this.finish(null);
    this.sound.stopAfter(null);
    if (resume) {
      this.sound.play();
      this.set({ playing: true });
    }
    if (pending.id) {
      const { state } = await this.api
        .cancel(pending.id)
        .catch(() => ({ state: "cancelled" as const }));
      // Too late to cancel: it is in the copy, where it can be removed.
      if (state === "inserted") await this.reload();
    }
    this.askNext();
  }

  async retry(question: string | null, text: string) {
    if (!question) {
      this.set({ notice: null });
      return this.ask(text);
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

  private finish(notice: Notice | null) {
    const pending = this.pending;
    this.pending = null;
    this.stops.patience?.();
    this.stops.poll?.();
    this.stops.hold?.();
    this.set({ notice });
    if (notice && pending && !pending.late) {
      this.sound.stopAfter(null);
      if (pending.held && !pending.pauseAfter) {
        this.sound.play();
        this.set({ playing: true });
      }
    }
  }

  private askNext() {
    const next = this.queue.shift();
    if (next) void this.ask(next);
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
  }

  /** An audio address ran out, or a file did not load. Try once with new addresses. */
  private async recover() {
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
      this.sound.go(this.snapshot.heard.index, time);
      this.sound.play();
      this.set({ playing: true });
    } catch {
      this.set({ playing: false, notice: { kind: "trouble" } });
    }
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
    this.speaking?.();
    this.sound.close();
  }
}
