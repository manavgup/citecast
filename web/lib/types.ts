// What the API returns (ES-02 section 8).

export type Origin = "script" | "acknowledgement" | "answer" | "bridge";

export type Position = {
  segment_version_id: string;
  sentence_id: string;
  word: number;
};

export type Render = {
  id: string;
  url: string;
  voice: string;
  duration_ms: number;
  sentences: { id: string; start_ms: number; words: [number, number][] }[];
};

export type Item = {
  id: string;
  segment_version_id: string;
  speaker_id: string;
  origin: Origin;
  chapter: number;
  sentences: [number, number];
  question_id: string | null;
  reviewed: boolean;
  render: Render | null;
};

export type Passage = {
  id: string;
  heading: string;
  text: string;
  page: number | null;
  source: string;
  url: string | null;
  /** The first letter of the quote, and the one after its last. */
  mark?: [number, number];
};

export type QuestionState =
  | "captured"
  | "preparing"
  | "inserted"
  | "not_covered"
  | "text_only"
  | "cancelled"
  | "failed"
  | "removed";

/** Where the script says more about it. */
export type Later = {
  segment_version_id: string;
  sentence_id: string;
  chapter: number;
};

export type Clip = {
  state: "listening" | "heard" | "unsure" | "nothing_heard" | "failed";
  text: string | null;
};

export type Question = {
  question_id: string;
  state: QuestionState;
  text: string;
  parent_question_id: string | null;
  anchor: Position;
  /** How far it is, while it is being prepared (ES-10 section 3). */
  step?: "finding" | "answering" | "checking" | "speaking" | null;
  result: {
    reason?: string;
    text?: string;
    partly?: boolean;
    missing?: string;
    later?: Later;
    test_model?: boolean;
  };
  say: { speaker_id: string; text: string; render: Render | null }[];
};

export type Playlist = {
  branch_id: string;
  version: number;
  newer_version_id: string | null;
  title: string;
  about: string;
  /** Who checked it. A sample has none. */
  label?: string | null;
  made_from_documents?: boolean;
  test_model?: boolean;
  chapters: {
    number: number;
    title: string;
    audio: { url: string; starts: Record<string, number> } | null;
  }[];
  voices: Record<string, string>;
  items: Item[];
  segments: Record<
    string,
    { id: string; words: string[]; citations: string[] }[]
  >;
  passages: Record<string, Passage>;
  suggestions: string[];
  /** If not, its answers were written by hand, with the episode. */
  made_from_documents: boolean;
  asking: "on" | "off" | "no_model";
  /** Spoken questions can be turned into text. */
  voice: boolean;
  questions: Question[];
};

export type Episode = {
  id: string;
  title: string;
  about: string | null;
  chapters: number;
  duration_ms: number | null;
  percent: number | null;
  label?: string | null;
};
