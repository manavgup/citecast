"use client";

import { Alert, Button } from "./ui";

/** After a refresh or a return from the list, offer the last saved word (PLY-006). */
export function ResumeOffer({
  onResume,
  onStartOver,
}: {
  onResume: () => void;
  onStartOver: () => void;
}) {
  return (
    <Alert>
      <p>
        Resume at the last saved word? It is at most 10 seconds behind where you
        were.
      </p>
      <div className="row" style={{ marginTop: 12 }}>
        <Button variant="primary" onClick={onResume}>
          Resume
        </Button>
        <Button onClick={onStartOver}>Start from the beginning</Button>
      </div>
    </Alert>
  );
}
