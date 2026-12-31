import type { Playlist } from "@/lib/types";
import { Tag } from "./ui";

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
        <Tag tone="green">Example answer</Tag>
      )}{" "}
      {test && <Tag>Test model</Tag>}
    </>
  );
}
