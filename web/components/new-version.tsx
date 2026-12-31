"use client";

import { Alert, Button, ButtonLink, Tag } from "./ui";

/** Offers a newer published version. Questions stay on this copy (PLY-021, D19). */
export function NewVersionOffer({
  version,
  onKeep,
  onOpen,
}: {
  version: string;
  onKeep: () => void;
  onOpen?: () => void;
}) {
  return (
    <Alert>
      <div className="row">
        <Tag tone="amber">New version</Tag>
        <b>A new version of this episode is ready</b>
      </div>
      <p>
        You can keep listening to this copy. Your questions do not move across
        to the new version.
      </p>
      <div className="row">
        <ButtonLink
          variant="primary"
          href={`/listen/${version}`}
          onClick={onOpen}
        >
          Open the new version
        </ButtonLink>
        <Button onClick={onKeep}>Keep this copy</Button>
      </div>
    </Alert>
  );
}
