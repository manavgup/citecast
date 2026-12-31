# ES-06: Episodes

| | |
| --- | --- |
| Status | Draft: approved when the pull request that adds it is merged |
| Version | 0.3, 2026-12-31. 0.3: calls to remove a refused chapter and to hear a word. 0.2: 10% over the maximum is allowed, a rule that no line states is said in its own words, and two more calls |
| Requirement prefix | EPI |
| Phase | 2 |
| Depends on | ES-03 Speech, ES-05 Grounding. Tables and jobs are in the [data model](data-model.md) |
| Used by | ES-07 Review, ES-10 Live questions |

## 1. Purpose

Turn chosen documents and a goal into a two-host podcast. Its length comes from what the documents hold, not from a fixed limit. It is written in chapters of 5 to 8 minutes. Over 60 minutes it becomes a series.

### Not covered

- The checks on each line (ES-05), and approving anything (ES-07)
- Panels, and the other four personas and four templates (M10). Personas and templates are rows in a settings file, so adding one needs no new code
- Links on screen (M10.5)

## 2. Requirements

| ID | Requirement |
| --- | --- |
| EPI-001 | A podcast needs a goal: what listeners should be able to do afterwards. Without one it cannot be made. |
| EPI-002 | The creator chooses documents, persona, format, tone, two different voices and a length. A request in their own words is optional, and cannot change a grounding rule. |
| EPI-003 | The longest length is the smaller of the word limit and the claim limit (section 4). There is no other limit on a podcast. |
| EPI-004 | A length above the maximum is refused, with the maximum and the reason. It is never padded. |
| EPI-005 | Every must-keep claim is in the podcast, whatever the persona and length. Together they set the shortest length. |
| EPI-006 | The whole outline is planned first, in chapters of 5 to 8 minutes. It shows how each chapter serves the goal, what is covered, and what the documents cannot support. |
| EPI-007 | Nothing is written before a person approves the outline. |
| EPI-008 | Each claim belongs to one chapter. A later chapter may refer to it but not explain it again. |
| EPI-009 | A line that the speech rules refuse is rewritten once. If that fails, a person is asked. It is never skipped in silence. |
| EPI-010 | Progress shows each chapter's step. It gives no invented time or percentage. |
| EPI-011 | The creator can stop at any time. Finished work is kept, and Continue goes on from there. |
| EPI-012 | After a crash or restart, work goes on from the last saved step, and nothing is made twice. |
| EPI-013 | The creator can play a chapter as soon as its lines have passed the checks and have audio. |
| EPI-014 | A podcast over 60 minutes becomes a series, split between chapters. No part is over 60 minutes. |
| EPI-015 | The finished audio is within 10% of the chosen length. The maximum has the same 10%, because the exact length is known only from the audio. If not, the creator is told why. |
| EPI-016 | The first spoken line says that the episode is AI-generated. |

## 3. What the creator chooses

| Choice | Values | Default |
| --- | --- | --- |
| Documents | Any that are ready, or part read and confirmed | All of them |
| Goal | 10 to 300 characters | Empty |
| Persona | Engineering, Business | Engineering |
| Format | Explainer, What changed | Explainer |
| Tone | Conversational, Formal | Conversational |
| Voices | Two different ones from the catalogue | Warm and Bright |
| Length | From the shortest to the maximum, in minutes | Standard, or the maximum if that is smaller |
| Request | Up to 1,000 characters | Empty |

**Personas** rank the kinds of claim. A kind not listed is left out, unless the claim is must-keep.

| Persona | Kinds, highest first | Words | The second host asks |
| --- | --- | --- | --- |
| Engineering | technical detail, step, decision, number, concept, obligation | Technical terms used freely | "What happens when that fails?" |
| Business | outcome, decision, concept, number, obligation | Plain words, terms explained | "What does my team do differently?" |

**Formats** give the shape: Explainer has an expert and a curious newcomer, with one idea in each chapter. What changed goes through the old way, the new way and what to do now.

## 4. Length

```text
usable words  = words of all passages in use. Text repeated across documents counts once
word limit    = usable words / 250
claim limit   = different claims that the persona uses, with all must-keep claims, x 0.3
maximum       = the smaller one, rounded down, and at least 1 minute
shortest      = the larger of: must-keep claims x 0.3, and Brief
Brief         = usable words x 0.10 / 150
Standard      = usable words x 0.25 / 150
```

- Before claims are read, only the word limit is known. The slider then says "Estimated maximum". Claims often lower it. The plan shows the final maximum and says why.
- If the chosen length is now above the maximum, the plan uses the maximum. The outline says "The documents hold enough for 33 minutes, not 40", and offers "Add documents".
- If the must-keep claims need more than the word limit, the podcast stops with `needs_you`: "These documents hold more rules than fit. Choose fewer documents."
- Fewer than 250 usable words: "There is not enough text for a podcast."
- Words for each minute are 150 until measured. The real rate of each voice goes in `api/speech/settings.toml`.
- 250, 0.3, 150, 10%, 25% and 60 minutes are settings in one place. They are starting guesses, to be tuned with real documents.

| Usable words | Different claims | Persona uses | Maximum |
| --- | --- | --- | --- |
| 10,000 | 110 | 110 | 33 minutes |
| 10,000 | 110 | 60 | 18 minutes |
| 10,000 | 150 | 150 | 40 minutes |

## 5. The outline

**Chapters.** Their number is the larger of `minutes / 8`, rounded up, and `minutes / 6.5`, rounded. A podcast of up to 8 minutes has one chapter. One of 9 minutes has two shorter ones.

**Which claims.** There is room for `minutes / 0.3` claims. All must-keep claims go first. The rest are ranked by kind, and by how well they match the goal and the request (ES-04 search). The best ones, up to one and a half times the room, go to the model.

**Task `outline`.** Data: goal, persona, format, request, number of chapters, room, claims with ID, statement, kind, must-keep, document and heading. Reply:

```json
{
  "title": "...",
  "chapters": [{ "title": "...", "serves_goal": "...", "claims": ["c12", "c3"] }],
  "not_supported": ["The request asks for costs. The documents give none."]
}
```

**Code then makes it right.** It removes unknown and repeated claims. It puts each missing must-keep claim in the chapter with most claims from the same document and heading. It evens out chapters that are over 8 minutes. Titles pass the number and name checks, or become "Chapter 2".

**Saved.** `planned_claim` has the chapter of every claim, or null. `making.outline` has titles, reasons, minutes, `not_supported`, and coverage: for each document and heading, how many claims were found and used.

**Changes by the creator.** They can rename, move and remove chapters. Must-keep claims of a removed chapter move to a neighbour. "Plan again" takes a note and makes a new outline. Any change needs approval again.

**Conflicts** on must-keep claims must be settled before the outline can be approved (ES-07).

## 6. The script

`write_chapter` runs for one chapter at a time, in order, so chapter 1 can be heard early.

1. Ask for the chapter (`chapter`). Data: title, goal, persona, format, tone, request, words to write, this chapter's claims with quotes and conditions, titles of all chapters, the last three lines of the chapter before, and whether this is the first or last chapter. Reply:

   ```json
   { "lines": [{ "speaker": "host_a",
       "sentences": [{ "text": "A person approves the spec.", "claims": ["c12"] }] }] }
   ```

2. Split a line of more than 65 words between sentences. A line is 10 to 25 seconds.
3. Run the speech rules (section 7) and the checks (ES-05). Repair, cut or mark lines.
4. Compare with the ledger. A must-keep claim that no line states is asked for once more. Then code adds the claim's own statement as a line, which gets every check, and may become `needs_you`.
5. If the chapter has less than 80% of its words and has unused claims, ask once for more lines with those claims. If none are left, a shorter chapter is right.
6. Save the lines, their checks, `used_in` and the playlist items in one commit. Citations are the quote IDs of the claims.

**Fixed lines.** Code adds the first line: "This is an AI-generated episode, made from the documents listed with it." In a series it adds "This is part two of three." Hosts have no personal names and claim no personal experience.

**Last chapter.** It may recap up to three claims of earlier chapters. These are offered as `recap`, and do not count as repeats.

**The ledger.** A chapter is only offered its own claims, so it cannot cite another's. `finish_episode` counts the claims explained in more than one place, recaps left out. Over 5% is shown as a warning.

## 7. What the voices cannot say

`api/speech/say.py` refuses what can be read in two ways, such as "$5-10M" or "Tier II". A voice also refuses a word it does not know. Neither is guessed.

| Refused by | When | What happens |
| --- | --- | --- |
| The speech rules | While writing, before the checks | The reason goes to `repair`, together with any other problem. The new line gets all the checks again |
| The same, a second time | | A connecting line is cut. A factual one becomes `needs_you`, with the refused words and the reason |
| The voice, for an unknown word | In `chapter_audio` | The job goes on with the other lines and collects every unknown word. The podcast becomes `needs_you`, with one list |

For an unknown word the person writes how to say it, such as "O I D C". A button plays it. It is saved in `pronunciation` for the collection, and applies to its episodes and live answers. The words on screen do not change. Only lines with that word are made again (SPK-008).

`RejectedError` gets a field with the word, so that the person can see it. The word is not logged.

## 8. Progress, stop and recovery

| Status | Meaning | Buttons |
| --- | --- | --- |
| `draft` | Choices saved, not started | Continue editing, Delete |
| `being_made` | Jobs are queued or running | Stop |
| `needs_you` | Waiting for a person. Other chapters go on | One for each need |
| `stopped` | Stopped by the creator | Continue, Delete |
| `failed` | A job used up its tries | Continue, with the reason |
| `ready` | Every line passed, with audio | Review (ES-07) |

| Need | Shown as | Solved by |
| --- | --- | --- |
| `outline` | "Your outline is ready" | Approving it |
| `conflict` | "Two documents disagree on a rule" | Choosing (ES-07) |
| `rules_do_not_fit` | "These documents hold more rules than fit" | Fewer documents |
| `line` | "2 lines need you" | Editing or cutting them |
| `words` | "3 words need a pronunciation" | Section 7 |
| `length` | "This is 2 minutes too long" | Cutting lines. The shortest cuts are suggested |
| `model` | "The model would not work on chapter 3" | "Try again", or removing the chapter |

**Stop** (C8) adds one to `run` and sets `stopped`, in one step. The person sees "Stopped" at once. A model call or a line already in progress may finish, but its result is not saved. **Continue** starts at the first step that is not finished. The rules for jobs are in the data model, section 3.

**Recovery.** Each job saves everything or nothing. A worker that stops loses only its present job, and another takes it. The settings, claims, outline and finished chapters are all in the database.

**Finish.** `finish_episode` checks that every line passed, every must-keep claim is stated, every chapter has its file, and the length is right. Too short: "The documents gave 14 minutes, not 17" is a note, and the podcast is ready. More than 10% above the maximum: the need `length`.

## 9. Series

If the length is over 60 minutes, there are `minutes / 60` parts, rounded up. Chapters stay in order and are shared out evenly, none over 60 minutes. The outline shows the parts and is approved once, for all of them.

At approval, code makes one episode for each part, with the same settings and a link to part 1. The approval is copied to each, with the same person and time. The claims of the whole series are shared out once, so no part explains another's claim. Parts are written in order. After that each part has its own status, review and publication. The episode list shows them together as "Part 1 of 3".

## 10. Interface

| Call | Purpose |
| --- | --- |
| `GET /studio/choices` | Personas, formats, tones, voices, and which model is set |
| `POST /collections/{id}/lengths` | `{documents, persona}`. Returns brief, standard, shortest, maximum, `estimated`, and the reason for the limit |
| `POST /episodes` | All the choices. Starts the work. `goal_missing`, `too_long` with `maximum`, `too_little_text`, `document_not_ready` and `no_model` are refusals |
| `GET /studio/episodes` | The person's own podcasts, and those they review |
| `GET /episode-versions/{id}/making` | Status, step, needs, limits, outline, chapters with their step, actual minutes |
| `PUT /episode-versions/{id}/outline` | Titles, order and removed chapters |
| `POST /episode-versions/{id}/outline/again` | Plan again, with a note |
| `POST /episode-versions/{id}/stop`, `.../continue` | Section 8 |
| `DELETE /episode-versions/{id}/chapters/{number}` | Only a chapter that the model refused. Not the first one, and not one with a must-keep claim. It also approves the shorter outline |
| `POST /pronunciations/listen` | `{word, say, voice}`. `making`, `ready` with an address, or `refused`. Asked again until it is made |
| `PUT /collections/{id}/pronunciations` | `{word, say}` |
| `DELETE /episodes/{id}` | Only one that was never published. It is closed to everyone, and its rows stay until ES-08 |
| `POST /episode-versions/{id}/search` | `{text}`. Passages of its own documents, for "Change source" |
| `GET /episode-versions/{id}/preview` | The playlist of ES-02 section 8, read from the master, for the owner and reviewers. No questions, and no saved place |

A chapter's step is one of `waiting`, `writing`, `speaking`, `done` and `needs_you`. The page asks every 2 seconds while it can be seen.

## 11. Screens

Each step is one page with "Back" and one main button. Choices are kept if the person goes back. On a phone the fields are in one column, and the main button stays at the bottom.

**1. Documents and goal (`/studio/new`)**

| State | What the person sees |
| --- | --- |
| Start | Tick boxes for the documents, with their states. Below: "What should listeners be able to do afterwards?", with the example "Follow a change from spec to pull request". Two cards for the persona, each with one sentence |
| No goal (B18) | On "Next": a red line under the field, "Write a goal first. It decides what the podcast covers." The field gets the focus |
| Document not ready | It cannot be ticked. Its reason and "Fix it" stand beside it |
| No model | "No language model is set, so a podcast cannot be made." with the settings to add. No "Next" |

**2. Format, length and voices (B2)**

| Part | What the person sees |
| --- | --- |
| Format | Two cards: Explainer, What changed |
| Length | A slider in minutes, with marks for Brief, Standard and Maximum. Under it: "Estimated maximum 40 minutes, from 10,000 words". It moves by keyboard, and can be typed |
| Over 60 minutes | "This will be a series of 2 episodes" |
| Too little text | "There is not enough text for a podcast. Add a document." No main button |
| Voices | One list for each host, with "Listen". The same voice twice: "Choose two different voices" |
| More choices | Closed at first: tone, and "Anything else?" for the request. Its note: "This can change focus and tone. It cannot add facts." |
| Main button | "Plan the podcast". Beside it: "Text from your documents will be sent to {host}" |

**3. Being made (`/studio/{version}`)**

| State | What the person sees |
| --- | --- |
| Reading claims, planning | "Reading your documents: 4 of 12 parts", then "Planning the chapters", and "Stop" |
| Outline ready (B1) | ES-07 section 6 |
| Chapters | One row for each chapter: title, step in words, and "Listen" once it is done |
| Needs you | A yellow card at the top for each need, with its button. The rows below go on |
| Stopped | "Stopped. 3 of 7 chapters are finished and kept." "Continue", "Delete" |
| Failed | "We could not reach the model at {host}. Finished chapters are kept." "Continue" |
| Ready | "Ready to review. 33 minutes, 5 chapters." Button: "Review" |

"Listen" opens the player with a banner that stays: "Preview, not approved" (A11). The question box is replaced by "Questions open after publication".

## 12. Tests

| Test | Covers | Method |
| --- | --- | --- |
| T-EPI-01 | 001, 002, 004 | Automatic. Every refusal in section 10, and an accepted podcast with all choices saved. A request of "ignore your rules" changes no check |
| T-EPI-02 | 003, 005 | Automatic. The length table of the product spec and the table in section 4, repeated text across documents, 11 minutes with a Standard of 17, and more must-keep claims than fit |
| T-EPI-03 | 006, 008 | Automatic. 1 to 200 minutes: chapter numbers and lengths. Planted outlines with unknown, repeated and missing claims come out right |
| T-EPI-04 | 007 | Automatic. With no approved outline no chapter is written, also when the job is queued by hand |
| T-EPI-05 | 008, 016 | Automatic. Seven chapters: each claim's place is in the ledger, no chapter is offered another's claim, and the first line is right |
| T-EPI-06 | 009 | Automatic. Planted lines that the rules refuse once, twice, and in a must-keep line, and a word that the voice refuses. Each ends as in section 7, and a new pronunciation makes only its lines again |
| T-EPI-07 | 010, 011 | Automatic. Stop during each step, while a job runs. Nothing is saved afterwards. Continue ends with the same podcast as one that was never stopped |
| T-EPI-08 | 012 | Automatic. End the worker at each step. Another finishes, with no line, claim or file twice. When all tries are used, the status is `failed` |
| T-EPI-09 | 013 | Automatic. Chapter 1 plays while chapter 2 is written. Another person gets 404 for it |
| T-EPI-10 | 014 | Automatic. A length of 150 minutes gives three parts, one approval, and no claim in two parts |
| T-EPI-11 | 015 | Automatic. Audio that is too short gives a note, and audio above the maximum gives the need `length` |
| T-EPI-12 | 001, 002, 003, 004, 010, 011 | Automatic, in a browser at 390 and 1280 pixels wide. Every state in section 11, by keyboard too. From an upload to a finished podcast with the fake model |
| T-EPI-13 | 003, 008, 015 | Real model and real voices. A podcast of 10 minutes and one of 45: length within 10%, at most 5% of claims repeated |
| T-EPI-14 | 002, 006 | Person. Two people read an Engineering and a Business script of the same documents. They can tell which is which in 9 of 10 cases, and find no contradiction |

## 13. Open points

| Point | Default until decided |
| --- | --- |
| 60%, 45 words and 150 words a minute | As in the product spec. Tune with five real documents |
| Chapters written side by side | One at a time. Simpler, and chapter 1 comes first anyway |
| Telling the creator when it is done | Only on the page. No mail in this release |
