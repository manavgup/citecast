// Plays lines through two audio elements in turn (ES-01 section 3.2, method A).
// Lines that run on in one file play without a stop. The spare element is ready with the next part.
import { runsOn, wordAt, type Line } from "./timeline";

export type Heard = { index: number; word: number; time: number };

export interface Sound {
  onMove: (heard: Heard) => void;
  /** Playback reached the end of the line it was asked to stop after. */
  onHeld: () => void;
  onEnd: () => void;
  onTrouble: (kind: "blocked" | "load", wasPlaying: boolean) => void;
  /** It should play, but the audio has not loaded yet. False again when it is heard, or stops. */
  onWait: (waiting: boolean) => void;
  readonly playing: boolean;
  readonly heard: Heard;
  setLines(lines: Line[], index: number, same: boolean): void;
  play(): void;
  pause(): void;
  go(index: number, time: number): void;
  stopAfter(index: number | null): void;
  setRate(rate: number): void;
  close(): void;
}

/** How much is kept ready, in seconds of listening (ES-01 section 3.3). */
const AHEAD = 30;
/** A shorter silence is not worth telling. */
const WAIT_MS = 300;

export class TwoElements implements Sound {
  onMove: Sound["onMove"] = () => {};
  onHeld: Sound["onHeld"] = () => {};
  onEnd: Sound["onEnd"] = () => {};
  onTrouble: Sound["onTrouble"] = () => {};
  onWait: Sound["onWait"] = () => {};

  playing = false;
  heard: Heard = { index: 0, word: 0, time: 0 };

  private lines: Line[] = [];
  private stop: number | null = null;
  private rate = 1;
  private timer = 0;
  private frame = 0;
  private pair: [HTMLAudioElement, HTMLAudioElement];
  private files: [string, string] = ["", ""];
  private active = 0;
  private waiting = 0;
  /** Whole files that were loaded ahead, and their addresses in this browser. */
  private loaded = new Map<string, string>();
  private loading = false;
  private closing = new AbortController();

  constructor() {
    this.pair = [new Audio(), new Audio()];
    this.pair.forEach((element, n) => {
      element.preload = "auto";
      // Without it, an iPhone may open the sound full screen, and stop it when locked.
      element.setAttribute("playsinline", "");
      element.addEventListener("ended", () => {
        if (n === this.active && this.playing) this.finishRun();
      });
      // A hidden tab's timers can slow to one a second. The sound's own event still comes, so the
      // voice stops where a question goes in.
      element.addEventListener("timeupdate", () => {
        if (document.hidden && n === this.active && this.playing) this.watch();
      });
      element.addEventListener("error", () => {
        if (n === this.active && element.src) {
          const wasPlaying = this.playing;
          this.pause();
          this.onTrouble("load", wasPlaying);
        }
      });
      element.addEventListener("waiting", () => {
        if (n === this.active && this.playing) this.expectSound();
      });
      element.addEventListener("playing", () => {
        if (n === this.active) this.stopWaiting();
      });
      // For example a phone call, or the pause key on a headset.
      element.addEventListener("pause", () => {
        const stopped = element.paused && !element.ended;
        if (n === this.active && this.playing && stopped) this.pause();
      });
    });
    document.addEventListener("visibilitychange", this.onVisible);
  }

  /** Hidden tabs pause animation frames. Correct the clock as soon as the tab is back. */
  private onVisible = () => {
    if (this.playing) this.watch();
  };

  private cancelWatch() {
    clearTimeout(this.timer);
    cancelAnimationFrame(this.frame);
    this.timer = 0;
    this.frame = 0;
  }

  /** Looks at the clock again. "left" is how many seconds of the file are still to be played. */
  private schedule(left: number) {
    this.cancelWatch();
    if (!this.playing) return;
    const wait = (left * 1000) / this.rate;
    // Animation frames keep the highlight close (ES-01 3.4). A hidden tab has none. Near the end
    // a timer wakes just in time, or the start of the next sentence would be heard.
    if (document.hidden || wait <= 40)
      this.timer = window.setTimeout(
        this.watch,
        Math.max(1, Math.min(40, wait)),
      );
    else this.frame = requestAnimationFrame(this.watch);
  }

  private get now(): HTMLAudioElement {
    return this.pair[this.active] as HTMLAudioElement;
  }

  setLines(lines: Line[], index: number, same: boolean) {
    this.lines = lines;
    this.stop = null;
    const files = new Set(lines.map((line) => line.file));
    for (const file of this.loaded.keys())
      if (!files.has(file)) this.forget(file);
    if (same) {
      this.heard = { ...this.heard, index };
      this.prepare();
      this.onMove(this.heard);
    } else {
      this.go(index, lines[index]?.start ?? 0);
    }
  }

  play() {
    const line = this.lines[this.heard.index];
    if (!line) return;
    this.playing = true;
    this.point(this.active, line, this.heard.time);
    this.start();
  }

  private start() {
    const element = this.now;
    element.playbackRate = this.rate;
    this.expectSound();
    element.play().then(
      () => {
        this.stopWaiting();
        this.prepare();
        this.watch();
      },
      (error: DOMException) => {
        if (error.name !== "NotAllowedError") return;
        this.pause();
        this.onTrouble("blocked", true);
      },
    );
  }

  private expectSound() {
    this.waiting ||= window.setTimeout(() => this.onWait(true), WAIT_MS);
  }

  private stopWaiting() {
    clearTimeout(this.waiting);
    this.waiting = 0;
    this.onWait(false);
  }

  pause() {
    this.playing = false;
    this.cancelWatch();
    this.stopWaiting();
    this.now.pause();
    this.onMove(this.heard);
  }

  go(index: number, time: number) {
    const line = this.lines[index];
    if (!line) return;
    this.stop = null;
    this.heard = { index, time, word: wordAt(line, time) };
    const playing = this.playing;
    this.playing = false;
    this.cancelWatch();
    this.now.pause();
    this.point(this.active, line, time);
    this.playing = playing;
    this.onMove(this.heard);
    if (playing) this.start();
  }

  stopAfter(index: number | null) {
    this.stop = index;
    if (this.playing) {
      this.prepare();
      this.watch();
    }
  }

  setRate(rate: number) {
    this.rate = rate;
    this.pair.forEach((element) => {
      element.defaultPlaybackRate = rate;
      element.playbackRate = rate;
    });
  }

  close() {
    this.playing = false;
    this.cancelWatch();
    document.removeEventListener("visibilitychange", this.onVisible);
    clearTimeout(this.waiting);
    this.closing.abort();
    [...this.loaded.keys()].forEach((file) => this.forget(file));
    this.pair.forEach((element) => {
      element.pause();
      element.removeAttribute("src");
      element.load();
    });
  }

  private point(which: number, line: Line, time: number) {
    const element = this.pair[which] as HTMLAudioElement;
    if (this.files[which] !== line.file || element.error) {
      if (element.error) this.forget(line.file);
      this.files[which] = line.file;
      element.src = this.loaded.get(line.file) ?? `/api${line.url}`;
      element.preservesPitch = true;
      element.defaultPlaybackRate = this.rate;
    }
    if (Math.abs(element.currentTime - time) > 0.02) element.currentTime = time;
  }

  /** The last line that plays without leaving the file. */
  private runEnd(): number {
    let index = this.heard.index;
    while (
      index !== this.stop &&
      runsOn(this.lines[index], this.lines[index + 1])
    )
      index++;
    return index;
  }

  private prepare() {
    const next = this.lines[this.runEnd() + 1];
    // Not sooner, because on a slow connection it would hold up what is playing.
    if (next && next.at < this.soon())
      this.point(1 - this.active, next, next.start);
    void this.loadAhead();
  }

  /** What starts before this time in the listener's copy must be ready. */
  private soon(): number {
    const { index, time } = this.heard;
    const line = this.lines[index];
    return line ? line.at + time - line.start + AHEAD * this.rate : 0;
  }

  /**
   * The two elements load their own files. Answers are short, so more files can be needed soon.
   * One at a time and in order, so that a slow connection brings the next one first.
   */
  private async loadAhead() {
    if (this.loading) return;
    const until = this.soon();
    const next = this.lines.find(
      (line, n) =>
        n > this.heard.index &&
        line.at < until &&
        !this.files.includes(line.file) &&
        !this.loaded.has(line.file),
    );
    if (!next) return;
    this.loading = true;
    let more = false;
    try {
      const { signal } = this.closing;
      const answer = await fetch(`/api${next.url}`, { signal });
      if (answer.ok) {
        const file = await answer.blob();
        // The lines can have changed, or the page can have closed.
        more = this.lines.some((line) => line.file === next.file);
        if (more && !signal.aborted)
          this.loaded.set(next.file, URL.createObjectURL(file));
      }
    } catch {
      // Tried again at the next line. If it still fails, the element that plays it says so.
    }
    this.loading = false;
    if (more && !this.closing.signal.aborted) void this.loadAhead();
  }

  private forget(file: string) {
    const address = this.loaded.get(file);
    if (address) URL.revokeObjectURL(address);
    this.loaded.delete(file);
  }

  private watch = () => {
    // Called from several places. Each would otherwise start one more loop.
    this.cancelWatch();
    if (!this.playing) return;
    const time = this.now.currentTime;
    const last = this.runEnd();
    let index = this.heard.index;
    while (index < last && time >= (this.lines[index]?.end ?? Infinity))
      index++;
    const line = this.lines[index];
    if (!line) return;
    const heard = { index, time, word: wordAt(line, time) };
    const moved = index !== this.heard.index;
    this.heard = heard;
    this.onMove(heard);
    if (moved) this.prepare();
    const left = (this.lines[last]?.end ?? 0) - time;
    if (left <= 0.004) this.finishRun();
    else this.schedule(left);
  };

  private finishRun() {
    this.cancelWatch();
    const last = this.runEnd();
    const next = this.lines[last + 1];
    const held = last === this.stop;
    if (held || !next) {
      this.playing = false;
      this.now.pause();
      this.stopWaiting();
      if (next) this.go(last + 1, next.start);
      else this.onMove(this.heard);
      if (held) this.onHeld();
      else this.onEnd();
      return;
    }
    const before = this.now;
    this.active = 1 - this.active;
    this.point(this.active, next, next.start);
    this.heard = { index: last + 1, time: next.start, word: 0 };
    this.onMove(this.heard);
    // The next file starts first, so that the join has no silence (PLY-007).
    this.start();
    before.pause();
  }
}
