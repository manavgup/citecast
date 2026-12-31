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

export class TwoElements implements Sound {
  onMove: Sound["onMove"] = () => {};
  onHeld: Sound["onHeld"] = () => {};
  onEnd: Sound["onEnd"] = () => {};
  onTrouble: Sound["onTrouble"] = () => {};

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

  constructor() {
    this.pair = [new Audio(), new Audio()];
    this.pair.forEach((element, n) => {
      element.preload = "auto";
      element.addEventListener("ended", () => {
        if (n === this.active && this.playing) this.finishRun();
      });
      element.addEventListener("error", () => {
        if (n === this.active && element.src) {
          const wasPlaying = this.playing;
          this.pause();
          this.onTrouble("load", wasPlaying);
        }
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

  private schedule() {
    this.cancelWatch();
    if (!this.playing) return;
    // Animation frames keep the highlight close (ES-01 3.4). A hidden tab needs a timer
    // so joins still happen while frames are paused.
    if (document.hidden) this.timer = window.setTimeout(this.watch, 40);
    else this.frame = requestAnimationFrame(this.watch);
  }

  private get now(): HTMLAudioElement {
    return this.pair[this.active] as HTMLAudioElement;
  }

  setLines(lines: Line[], index: number, same: boolean) {
    this.lines = lines;
    this.stop = null;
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
    element.play().then(
      () => {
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

  pause() {
    this.playing = false;
    this.cancelWatch();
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
    this.pair.forEach((element) => {
      element.pause();
      element.removeAttribute("src");
      element.load();
    });
  }

  private point(which: number, line: Line, time: number) {
    const element = this.pair[which] as HTMLAudioElement;
    if (this.files[which] !== line.file || element.error) {
      this.files[which] = line.file;
      element.src = `/api${line.url}`;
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
    if (next) this.point(1 - this.active, next, next.start);
  }

  private watch = () => {
    this.timer = 0;
    this.frame = 0;
    if (!this.playing) return;
    const time = this.now.currentTime;
    const last = this.runEnd();
    let index = this.heard.index;
    while (index < last && time >= (this.lines[index]?.end ?? Infinity))
      index++;
    const line = this.lines[index];
    if (!line) return;
    const heard = { index, time, word: wordAt(line, time) };
    this.heard = heard;
    this.onMove(heard);
    const left = (this.lines[last]?.end ?? 0) - time;
    if (left <= 0.004) this.finishRun();
    else this.schedule();
  };

  private finishRun() {
    this.cancelWatch();
    const last = this.runEnd();
    const next = this.lines[last + 1];
    const held = last === this.stop;
    if (held || !next) {
      this.playing = false;
      this.now.pause();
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
    before.pause();
    this.onMove(this.heard);
    this.start();
  }
}
