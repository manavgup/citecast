// What Studio asks the API, and what it answers (ES-04 section 8, ES-06 section 10, ES-07 section 8).
import { api, ApiError, call, type Api } from "./api";
import type { Passage, Playlist, Render } from "./types";

export type Collection = { id: string; name: string };
export type DocumentState = "reading" | "ready" | "part_read" | "not_added";
export type StudioDocument = {
  id: string;
  name: string;
  version_id: string;
  number: number;
  kind: string;
  state: DocumentState;
  problem: string | null;
  missing: { page: number; why: string }[] | null;
  /** The first page or part with words such as "ignore your instructions" (ES-05 section 7). */
  told_ai: { page: number | null } | null;
  pages: number | null;
  usable_words: number | null;
  confirmed: boolean;
  usable: boolean;
  /** A later file that cannot be used, or not yet. The document goes on with this version. */
  newer: Omit<StudioDocument, "newer"> | null;
};
export type ModelSet = {
  provider: string | null;
  model?: string;
  host?: string;
  problem?: string;
};
type Choice = { id: string; label: string; about?: string };
export type Choices = {
  personas: Choice[];
  formats: Choice[];
  tones: Choice[];
  voices: Choice[];
  default_voices: Record<string, string>;
  model: ModelSet;
};
export type Limits = {
  usable_words: number;
  brief: number;
  standard: number;
  shortest: number;
  maximum: number;
  estimated: boolean;
  reason: "words" | "claims";
  rules_do_not_fit: boolean;
};
export type NewPodcast = {
  collection_id: string;
  documents: string[];
  takes_precedence: string[];
  goal: string;
  persona: string;
  template: string;
  tone: string;
  request: string;
  voices: Record<string, string>;
  minutes: number;
};
export type Status =
  "draft" | "being_made" | "needs_you" | "stopped" | "failed" | "ready";
export type Need = {
  kind: string;
  count?: number;
  chapter?: number;
  line?: string;
  words?: string[];
  why?: string;
  minutes?: number;
  maximum?: number;
  cuts?: string[];
  claims?: string[];
};
export type Claim = {
  id: string;
  statement: string;
  conditions: string[];
  must_keep: boolean;
  document: string;
  heading: string | null;
  page: number | null;
};
export type Conflict = {
  id: string;
  about: string;
  must_keep: boolean;
  settled: "a" | "b" | "both" | null;
  settled_by: string | null;
  settled_at: string | null;
  a: Claim & { passage: Passage };
  b: Claim & { passage: Passage };
};
export type OutlineChapter = {
  number: number;
  title: string;
  serves_goal: string;
  minutes: number;
  claims: Claim[];
};
export type Note = {
  code: string;
  wanted?: number;
  minutes?: number;
  reason?: string;
  document?: string;
  share?: number;
};
export type Outline = {
  minutes: number;
  parts: number[];
  chapters: OutlineChapter[];
  not_supported: string[];
  notes: Note[];
  coverage: {
    document: string;
    heading: string | null;
    found: number;
    used: number;
    left_out: string[];
  }[];
  conflicts: Conflict[];
};
export type Approval = { by: string; at: string; audience: string | null };
export type Making = {
  episode_id: string;
  episode_version_id: string;
  number: number;
  title: string;
  mine: boolean;
  published: boolean;
  withdrawn: boolean;
  part: number;
  parts: number;
  goal: string;
  persona: string;
  template: string;
  voices: Record<string, string>;
  test_model: boolean;
  host: string;
  documents: { id: string; name: string; number: number }[];
  status: Status;
  step: "claims" | "plan" | "outline" | "chapters" | "finish" | "done";
  needs: Need[];
  claims_read: { done: number; of: number };
  limits: Limits | null;
  outline: Outline | null;
  chapters: {
    number: number;
    title: string;
    step: "waiting" | "writing" | "speaking" | "done" | "needs_you";
    lines: number;
    duration_ms: number | null;
  }[];
  duration_ms: number;
  approvals: Partial<Record<"outline" | "script" | "publication", Approval>>;
  hashes: Record<string, string>;
  people: { name: string; role: "reviewer" | "listener" }[];
  label: string | null;
};
export type Podcast = {
  episode_version_id: string;
  episode_id: string;
  title: string;
  number: number;
  published_at: string | null;
  status: Status;
  step: Making["step"];
  needs: Need[];
  mine: boolean;
  owner: string;
  part: number | null;
  parts: number;
  withdrawn_at: string | null;
  withdrawn_why: string | null;
  source_updated: boolean;
  label: string | null;
};
export type Sentence = { id?: string; text: string; citations: string[] };
export type LineProblem = { sentence: string; code: string; detail: string };
export type LineState = "checked" | "look_at_this" | "needs_you" | "approved";
export type ScriptLine = {
  id: string;
  /** Stays the same when the words change. The ID does not. */
  segment: string;
  speaker_id: string;
  sentences: Sentence[];
  factual: boolean;
  fixed: boolean;
  state: LineState;
  problems: LineProblem[];
  warnings: LineProblem[];
  suggestion: Sentence[] | null;
  claims: string[];
  approved_by: string[];
  overruled: { by: string; why: string }[];
  render: Render | null;
  edit: {
    id: string;
    state: "checking" | "failed";
    sentences: Sentence[];
    problems: LineProblem[];
    suggestion: Sentence[] | null;
  } | null;
};
export type Script = {
  chapters: {
    number: number;
    title: string;
    lines: ScriptLine[];
    cut: {
      id: string;
      speaker_id: string;
      sentences: Sentence[];
      why: string;
      cut_by: string | null;
    }[];
  }[];
  claims: Record<
    string,
    {
      statement: string;
      must_keep: boolean;
      conditions: string[];
      quotes: string[];
    }
  >;
  passages: Record<string, Passage>;
  hashes: Record<string, string>;
  approvals: Making["approvals"];
};
export type SourcePage = {
  document: string;
  document_version_id: string;
  kind: string;
  version: number;
  added: string;
  page: number | null;
  part: number;
  parts: number;
  passages: {
    id: string;
    heading: string | null;
    kind: string;
    text: string;
    left_out: string | null;
  }[];
  passage_id?: string;
  mark?: [number, number];
  original: string;
};
export type Hit = {
  id: string;
  document: string;
  page: number | null;
  heading: string | null;
  text: string;
};

const version = (id: string) => `/episode-versions/${encodeURIComponent(id)}`;

const LARGEST_FILE = 50_000_000;

/** One request for each file. The name goes in a header, because an address can be logged. */
function send(
  path: string,
  file: File,
  onSent: (share: number) => void,
  signal: AbortSignal,
): Promise<void> {
  return new Promise((resolve, reject) => {
    // Not sent at all, because the answer is known.
    if (file.size > LARGEST_FILE)
      return reject(new ApiError(413, "too_large", {}));
    // Not fetch, which cannot tell how much has been sent.
    const request = new XMLHttpRequest();
    request.open("POST", `/api${path}`);
    request.setRequestHeader("X-File-Name", encodeURIComponent(file.name));
    request.upload.onprogress = (event) =>
      onSent(event.loaded / Math.max(1, event.total));
    request.onerror = () => reject(new ApiError(0, "offline", {}));
    request.onabort = () => reject(new ApiError(0, "cancelled", {}));
    request.onload = () => {
      if (request.status < 300) return resolve();
      let code = "failed";
      try {
        const told = JSON.parse(request.responseText) as {
          detail?: { code?: string };
        };
        code = told.detail?.code ?? code;
      } catch {
        // Not an answer of ours, for example from a proxy.
      }
      reject(new ApiError(request.status, code, {}));
    };
    signal.addEventListener("abort", () => request.abort());
    request.send(file);
  });
}

export const studio = {
  collection: async () => {
    const found = await call<{ collections: Collection[] }>(
      "GET",
      "/collections",
    );
    const first = found.collections[0]!;
    return call<Collection & { documents: StudioDocument[] }>(
      "GET",
      `/collections/${first.id}`,
    );
  },
  add: (
    collection: string,
    file: File,
    onSent: (share: number) => void,
    signal: AbortSignal,
  ) => send(`/collections/${collection}/documents`, file, onSent, signal),
  replace: (
    document: string,
    file: File,
    onSent: (share: number) => void,
    signal: AbortSignal,
  ) => send(`/documents/${document}/versions`, file, onSent, signal),
  confirm: (id: string) =>
    call<void>("POST", `/document-versions/${id}/confirm`),
  uses: (id: string) =>
    call<{ podcasts: { title: string }[] }>(
      "GET",
      `/documents/${id}/uses`,
    ).then((r) => r.podcasts),
  deleteDocument: (id: string) =>
    call<void>("DELETE", `/documents/${id}?withdraw=true`),
  choices: () => call<Choices>("GET", "/studio/choices"),
  podcasts: () =>
    call<{ episodes: Podcast[] }>("GET", "/studio/episodes").then(
      (r) => r.episodes,
    ),
  lengths: (collection: string, documents: string[], persona: string) =>
    call<Limits>("POST", `/collections/${collection}/lengths`, {
      documents,
      persona,
    }),
  create: (podcast: NewPodcast) =>
    call<{ episode_version_id: string }>("POST", "/episodes", podcast).then(
      (r) => r.episode_version_id,
    ),
  deletePodcast: (episode: string) =>
    call<void>("DELETE", `/episodes/${episode}`),
  making: (id: string) => call<Making>("GET", `${version(id)}/making`),
  stop: (id: string) => call<void>("POST", `${version(id)}/stop`),
  goOn: (id: string) => call<void>("POST", `${version(id)}/continue`),
  removeChapter: (id: string, chapter: number) =>
    call<void>("DELETE", `${version(id)}/chapters/${chapter}`),
  changeOutline: (
    id: string,
    title: string,
    chapters: { number: number; title: string }[],
  ) => call<void>("PUT", `${version(id)}/outline`, { title, chapters }),
  planAgain: (id: string, note: string) =>
    call<void>("POST", `${version(id)}/outline/again`, { note }),
  settle: (conflict: string, settled: "a" | "b" | "both") =>
    call<void>("POST", `/conflicts/${conflict}`, { settled }),
  approve: (id: string, kind: "outline" | "script", hash: string) =>
    call<void>("POST", `${version(id)}/approvals`, { kind, hash }),
  publish: (id: string, audience: "me" | "shared", hash: string) =>
    call<void>("POST", `${version(id)}/approvals`, {
      kind: "publication",
      hash,
      audience,
    }),
  script: (id: string) => call<Script>("GET", `${version(id)}/script`),
  approveLine: (id: string, line: string) =>
    call<void>("POST", `${version(id)}/lines/${line}/approve`),
  /** `seen` holds the lines on the screen. The API refuses if others wait now. */
  approveChapter: (id: string, chapter: number, seen: string[]) =>
    call<{ approved: number }>(
      "POST",
      `${version(id)}/chapters/${chapter}/approve`,
      { lines: seen },
    ),
  cut: (id: string, line: string) =>
    call<void>("POST", `${version(id)}/lines/${line}/cut`),
  overrule: (id: string, line: string, why: string) =>
    call<void>("POST", `${version(id)}/lines/${line}/overrule`, { why }),
  edit: (id: string, line: string, sentences: Sentence[]) =>
    call<{ line: string }>("PUT", `${version(id)}/lines/${line}`, {
      sentences: sentences.map(({ text, citations }) => ({ text, citations })),
    }),
  search: (id: string, text: string) =>
    call<{ passages: Hit[] }>("POST", `${version(id)}/search`, { text }).then(
      (r) => r.passages,
    ),
  people: (episode: string, people: Record<string, "reviewer" | "listener">) =>
    call<void>("PUT", `/episodes/${episode}/people`, { people }),
  newVersion: (episode: string, why: "correct" | "documents") =>
    call<{ episode_version_id: string }>(
      "POST",
      `/episodes/${episode}/versions`,
      { why },
    ).then((r) => r.episode_version_id),
  withdraw: (episode: string) =>
    call<void>("POST", `/episodes/${episode}/withdraw`),
  restore: (episode: string) =>
    call<void>("POST", `/episodes/${episode}/restore`),
  hearWord: (word: string, say: string, voice: string) =>
    call<{ state: "making" | "ready" | "refused"; url: string | null }>(
      "POST",
      "/pronunciations/listen",
      { word, say, voice },
    ),
  pronounce: (word: string, say: string) =>
    studio
      .collection()
      .then(({ id }) =>
        call<void>("PUT", `/collections/${id}/pronunciations`, { word, say }),
      ),
  quote: (id: string) => call<SourcePage>("GET", `/quotes/${id}`),
  text: (id: string, part: number) =>
    call<SourcePage>("GET", `/document-versions/${id}/text?part=${part}`),
  preview: (id: string) => call<Playlist>("GET", `${version(id)}/preview`),
};

/** For the player: the finished chapters. It saves no place and asks nothing (ES-06 section 10). */
export const previewApi = (id: string): Api => ({
  ...api,
  playlist: () => studio.preview(id),
  progress: () => Promise.resolve({ position: null, other_device: null }),
  saveProgress: () => Promise.resolve(),
  follow: () => () => {},
});

const minutes = (count: number) =>
  `${count} ${count === 1 ? "minute" : "minutes"}`;
export const long = (ms: number) =>
  minutes(Math.max(1, Math.round(ms / 60_000)));
export { minutes };

export const plural = (count: number, one: string, many = `${one}s`) =>
  `${count.toLocaleString("en")} ${count === 1 ? one : many}`;

/** Why a file was not added (ES-04 section 5). */
export const FILE_PROBLEMS: Record<string, string> = {
  no_text: "This looks like a scan, so there is no text to read.",
  damaged: "This file is damaged and could not be opened.",
  password:
    "This file needs a password. Save a copy without one and add it again.",
  unknown_kind: "We can read PDF, Word, PowerPoint, Markdown and text files.",
  too_large: "This file is over 50 MB or 1,000 pages.",
  too_little: "This file has almost no text.",
  empty: "This file is empty.",
  took_too_long: "Reading took too long. Try a smaller file.",
  offline: "The file was not sent. Check your connection and try again.",
};

/** What went wrong with a press, in words. The codes are those of the API. */
const REFUSALS: Record<string, string> = {
  offline: "We could not reach Citecast. Check your connection and try again.",
  changed: "Someone changed this meanwhile. Look at it again.",
  conflict: "Settle the disagreement between the documents first.",
  must_keep: "This holds a rule that must stay.",
  last_line: "A chapter needs at least one line.",
  fixed: "This line says that the episode is AI-generated, so it stays.",
  needs_you: "This line has to be put right first.",
  lines_not_approved: "Some lines are not approved yet.",
  being_checked:
    "An edited line is still being checked. Try again in a moment.",
  needs_a_reviewer: "Someone else has to approve the script first.",
  script_not_approved: "The script is not approved yet.",
  outline_not_approved: "The outline is not approved.",
  not_ready: "The podcast is not ready yet.",
  line: "A line still needs you.",
  silent: "A chapter has no audio yet.",
  only_owner: "Only the person who made this podcast can do that.",
  owner_is_no_reviewer: "The reviewer has to be someone other than you.",
  cannot_overrule: "This has to be fixed in the line. Nobody can overrule it.",
  draft_exists: "There is already a new version that is not published.",
  document_deleted:
    "A document behind this podcast was deleted, so it cannot come back.",
  no_model: "No language model is set, so a podcast cannot be made.",
  too_little_text: "There is not enough text for a podcast. Add a document.",
  document_not_ready: "A document you chose cannot be used yet.",
  first_chapter:
    "The first chapter says that the episode is AI-generated, so it has to stay. Try again instead.",
  one_word: "Give one word at a time.",
  plain_words:
    "Use plain letters, with spaces between letters that are said one by one.",
  same_voice: "Choose two different voices.",
  published: "This version is published, so it cannot change.",
  not_found: "This does not exist, or you do not have access to it.",
};

export function inWords(error: unknown): string {
  if (!(error instanceof ApiError)) return "That did not work. Try again.";
  if (error.code === "unknown_people") {
    const names = (error.detail.names as string[]).join(", ");
    return `Nobody can sign in with this name: ${names}.`;
  }
  if (error.code === "too_long")
    return `These documents hold enough for ${minutes(Number(error.detail.maximum))} at most.`;
  return REFUSALS[error.code] ?? "That did not work. Try again.";
}

/** Why a check refused a line, or warns about it (ES-05 section 5). */
export function problemInWords({ code, detail }: LineProblem): string {
  const said: Record<string, string> = {
    no_source: detail
      ? `“${detail}” states something, but no source is given for it.`
      : "A sentence has no source.",
    number: `“${detail}” is not in the source.`,
    name: `The name “${detail}” is not in the source.`,
    address: `“${detail}” is an address. The hosts never read one aloud.`,
    cannot_say: `The voices cannot say this without guessing: ${detail}`,
    support: `The source does not support this. ${detail}`,
    states_fact: `This sentence states a fact without a source. ${detail}`,
    condition: `A condition is missing: “${detail}”.`,
    must_keep:
      "No other line states this rule, so this line has to keep stating it.",
    table: `“${detail}” comes from a table in a PDF. Check that it stands under the right title.`,
    not_needed: `The model left out a condition. ${detail}`,
    negative: `The source says “${detail}”, and the line does not.`,
  };
  return (said[code] ?? `A check did not pass. ${detail}`).trim();
}

/** Why the work stopped (ES-05 section 8). */
export function failureInWords(why: string, host: string): string {
  const model = host ? `the model at ${host}` : "the model";
  const said: Record<string, string> = {
    NoModelError: "No language model is set.",
    SettingsError: "A setting of the model is missing or wrong.",
    UnreachableError: `We could not reach ${model}.`,
    BusyError: `We could not reach ${model}. It asked us to wait.`,
    CertificateError: `We do not trust the certificate of ${model}.`,
    KeyRefusedError: `The key was refused by ${model}.`,
    UnknownModelError: `The name of the model is not known at ${host || "its address"}.`,
    BadReplyError: `The answers of ${model} did not have the right form.`,
    too_little_text: "There is not enough text for a podcast.",
  };
  return said[why.split(":")[0]!.trim()] ?? "A step did not work.";
}
