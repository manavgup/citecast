import type { Clip, Episode, Playlist, Position, Question } from "./types";

export class ApiError extends Error {
  constructor(
    readonly status: number,
    readonly code: string,
    readonly detail: Record<string, unknown>,
  ) {
    super(code);
  }
}

export async function call<T>(
  method: string,
  path: string,
  body?: unknown,
  keepalive = false,
): Promise<T> {
  let answer: Response;
  const recording = body instanceof Blob;
  try {
    answer = await fetch(`/api${path}`, {
      method,
      keepalive,
      headers:
        body && !recording ? { "Content-Type": "application/json" } : undefined,
      body: recording ? body : body ? JSON.stringify(body) : undefined,
    });
  } catch {
    throw new ApiError(0, "offline", {});
  }
  if (!answer.ok) {
    const told = (await answer.json().catch(() => ({}))) as {
      detail?: Record<string, unknown>;
    };
    const detail = told.detail ?? {};
    throw new ApiError(answer.status, String(detail.code ?? "failed"), detail);
  }
  return (answer.status === 204 ? undefined : await answer.json()) as T;
}

export const api = {
  signIn: (name: string, password: string) =>
    call<void>("POST", "/sessions", { name, password }),
  signOut: () => call<void>("DELETE", "/sessions"),
  me: () => call<{ name: string }>("GET", "/me"),
  episodes: () =>
    call<{ episodes: Episode[] }>("GET", "/episodes").then((r) => r.episodes),
  open: (version: string) =>
    call<{ branch_id: string }>(
      "POST",
      `/episode-versions/${encodeURIComponent(version)}/branch`,
    ).then((r) => r.branch_id),
  playlist: (branch: string) =>
    call<Playlist>("GET", `/branches/${branch}/playlist`),
  ask: (
    branch: string,
    body: {
      request_id: string;
      branch_version: number;
      text: string;
      anchor: Position;
      input?: "voice";
    },
  ) =>
    call<{ question_id: string }>("POST", `/branches/${branch}/questions`, {
      input: "text",
      ...body,
    }).then((r) => r.question_id),
  sendClip: (branch: string, recording: Blob) =>
    call<{ clip_id: string }>(
      "POST",
      `/branches/${branch}/clips`,
      recording,
    ).then((r) => r.clip_id),
  clip: (id: string) => call<Clip>("GET", `/clips/${id}`),
  forgetClip: (id: string) => call<void>("DELETE", `/clips/${id}`),
  question: (id: string) => call<Question>("GET", `/questions/${id}`),
  cancel: (id: string) =>
    call<{ state: Question["state"] }>("POST", `/questions/${id}/cancel`),
  retry: (id: string) => call<unknown>("POST", `/questions/${id}/retry`),
  remove: (id: string, version: number, followups: boolean) =>
    call<unknown>(
      "DELETE",
      `/questions/${id}?branch_version=${version}&include_followups=${followups}`,
    ),
  /**
   * Hears when the copy changes, for example on another device. Returns how to stop.
   *
   * A browser gives up after one bad answer, so this connects again itself, with growing delays.
   * A hidden window is not connected, because a browser allows only a few connections to one site.
   */
  follow: (
    branch: string,
    seen: number,
    onChange: (version: number) => void,
  ) => {
    let source: EventSource | null = null;
    let wait = 1000;
    let timer = 0;
    let last = seen;
    const stop = () => {
      clearTimeout(timer);
      source?.close();
      source = null;
    };
    const connect = () => {
      stop();
      if (document.hidden) return;
      const here = new EventSource(
        `/api/branches/${branch}/events?seen=${last}`,
      );
      source = here;
      here.addEventListener("open", () => (wait = 1000));
      here.addEventListener("change", (event: MessageEvent<string>) => {
        last = (JSON.parse(event.data) as { version: number }).version;
        onChange(last);
      });
      here.addEventListener("error", () => {
        if (here.readyState !== EventSource.CLOSED) return;
        timer = window.setTimeout(connect, wait);
        wait = Math.min(wait * 2, 60_000);
      });
    };
    connect();
    document.addEventListener("visibilitychange", connect);
    return () => {
      document.removeEventListener("visibilitychange", connect);
      stop();
    };
  },
  progress: (branch: string, device: string) =>
    call<{ position: Position | null; other_device: Position | null }>(
      "GET",
      `/branches/${branch}/progress?device_id=${device}`,
    ),
  saveProgress: (
    branch: string,
    body: { position: Position; percent: number; device_id: string },
  ) => call<void>("PUT", `/branches/${branch}/progress`, body, true),
};

export type Api = typeof api;
