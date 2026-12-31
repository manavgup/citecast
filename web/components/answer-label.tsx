import type { Playlist } from "@/lib/types";

/** Every answer the listener gets says what it is (PLY-017), also when it is only text. */
export function AnswerLabel({
  playlist,
  test = false,
}: {
  playlist: Playlist;
  test?: boolean;
}) {
  return (
    <>
      {playlist.made_from_documents ? (
        "Checked against sources by AI. Not expert-reviewed."
      ) : (
        <span className="tag green">Example answer</span>
      )}{" "}
      {test && <span className="tag">Test model</span>}
    </>
  );
}
