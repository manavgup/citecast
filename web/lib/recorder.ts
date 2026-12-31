// Records one spoken question. The sound stays in memory, and the microphone is let go after it.

/** What the engine can hear at once, less a moment to stop in (ES-10 section 11). */
export const LONGEST_MS = 29_500;

export type Recorder = {
  /** Ends it, and gives the recording. */
  stop: () => Promise<Blob>;
  /** Throws the recording away. */
  cancel: () => void;
};

export async function record(): Promise<Recorder> {
  const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
  const letGo = () => stream.getTracks().forEach((track) => track.stop());
  try {
    const media = new MediaRecorder(stream);
    const parts: Blob[] = [];
    media.addEventListener("dataavailable", (event) => parts.push(event.data));
    const ended = new Promise<Blob>((resolve) =>
      media.addEventListener("stop", () => {
        letGo();
        resolve(new Blob(parts, { type: media.mimeType }));
      }),
    );
    media.start();
    const stop = () => {
      if (media.state !== "inactive") media.stop();
      return ended;
    };
    return { stop, cancel: () => void stop() };
  } catch (error) {
    letGo();
    throw error;
  }
}
