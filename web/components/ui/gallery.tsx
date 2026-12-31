"use client";

import { useState } from "react";

import { Alert } from "./alert";
import { Button, ButtonLink } from "./button";
import { Card } from "./card";
import { Field } from "./field";
import { IconButton } from "./icon-button";
import { Tag } from "./tag";

/** Shared controls in each state, for later player screens and for the M6.1 check. */
export function ControlGallery() {
  const [asked, setAsked] = useState(0);
  return (
    <div className="gallery">
      <p className="quiet">Colours, type and shared controls</p>
      <h1>Shared controls</h1>
      <p>
        These are the controls later player screens use. Every one works by
        keyboard, and text contrast is at least 4.5:1.
      </p>

      <Card>
        <h2>Type</h2>
        <p className="quiet">Quiet text, 13 pixels</p>
        <p>Body text, 15 pixels, Inter.</p>
        <h2>A heading</h2>
      </Card>

      <Card>
        <h2>Buttons</h2>
        <div className="row">
          <Button>Secondary</Button>
          <Button variant="primary" onClick={() => setAsked(asked + 1)}>
            Primary
          </Button>
          <Button variant="plain">Plain</Button>
          <Button disabled>Disabled</Button>
          <Button variant="primary" disabled>
            Primary disabled
          </Button>
          <ButtonLink href="/">Link as button</ButtonLink>
        </div>
        <p className="quiet" role="status">
          Primary pressed {asked} {asked === 1 ? "time" : "times"}
        </p>
      </Card>

      <Card>
        <h2>Play</h2>
        <div className="row">
          <IconButton label="Play">
            <PlayMark />
          </IconButton>
          <IconButton label="Pause">
            <PauseMark />
          </IconButton>
          <IconButton label="Play, disabled" disabled>
            <PlayMark />
          </IconButton>
        </div>
      </Card>

      <Card>
        <h2>Fields</h2>
        <div className="gallery-fields">
          <Field label="Name" name="demo-name" autoComplete="username" />
          <Field
            label="Question"
            name="demo-question"
            placeholder="Ask about this podcast"
          />
          <Field
            label="Disabled"
            name="demo-off"
            disabled
            value="Cannot edit"
          />
        </div>
      </Card>

      <Card>
        <h2>Tags</h2>
        <div className="row">
          <Tag>AI-generated</Tag>
          <Tag tone="blue">Your copy</Tag>
          <Tag tone="green">Example answer</Tag>
          <Tag tone="amber">Not covered</Tag>
          <Tag tone="red">Failed</Tag>
        </div>
      </Card>

      <Alert>That name or password is not right.</Alert>
    </div>
  );
}

function PlayMark() {
  return (
    <svg width="20" height="20" viewBox="0 0 18 18" fill="#fff" aria-hidden>
      <path d="M4 1.5v15l12-7.5z" />
    </svg>
  );
}

function PauseMark() {
  return (
    <svg width="20" height="20" viewBox="0 0 18 18" fill="#fff" aria-hidden>
      <path d="M3 2h4v14H3zM11 2h4v14h-4z" />
    </svg>
  );
}
