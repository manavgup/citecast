# Spec and wireframe discrepancies

Reviewed 2026-12-30: product spec (revision 112), ES-01 to ES-03 (0.1) and the 18 version 2 wireframes. Version 1 wireframes were checked only for screens that version 2 lost.

**Fix in** says what is wrong: the spec, the wireframe (WF), or both. Each item has a proposed answer. Items marked **Decide** needed Manav's choice; he accepted every proposed answer on 2026-12-30 (D13 to D20).

**Status** was last updated on 2026-12-30, against product spec revision 125, ES-01 to ES-03 (0.2) and the "Phase 1 build set" and "Version 2, whole product" wireframe pages. *Closed* means both the specs and the wireframes now agree. *Phase 2*, *3* or *4* means it is still open and must be settled before that phase starts.

## A. They contradict each other

| ID | Spec says | Wireframe says | Proposed answer | Fix in | Status |
| --- | --- | --- | --- | --- | --- |
| A1 | A spoken question goes **before** the interrupted sentence (BRN-008) | Phone screens 6 to 8 show a spoken question at 0:30 landing at 0:32, which is the rule for typed ones | Show it at the start of that sentence, about 0:20 | WF | Closed |
| A2 | Voice questions are uploaded as short clips after the listener stops | Screens 4 and 6 show words appearing **while** the listener speaks | **Decide.** Show the text after they stop. Live text needs streaming recognition | WF | Closed |
| A3 | Hosts state both sides of a conflict between documents | Screen 11 stops the podcast until a person resolves the conflict | **Decide.** Stop only when the conflict involves a must-keep rule | Both | Closed |
| A4 | Product spec label: "AI-generated, not reviewed" | "Checked against sources by AI. Not expert-reviewed." (also PLY-017) | Use the wireframe wording everywhere | Spec | Closed |
| A5 | Speed control is required (PLY-001) | Missing from the desktop player and the panel; present on the phone | Add it | WF | Closed |
| A6 | Each question is a labelled, selectable mark on the timeline, also at 390 pixels wide (PLY-013) | Desktop shows an unlabelled band. The phone shows no marks and no chapter scale | Add a labelled button; use the chapter scale on phones | WF | Closed |
| A7 | The acknowledgement and bridge lines are saved in the episode | Screen 3 shows only the answer | Show all three lines | WF | Closed |
| A8 | Answers have 40 to 90 words and restate the question | The example has about 30 words and does not restate it, yet adds 34 seconds | Correct the example | WF | Closed |
| A9 | First release has two personas and one collection (D5) | Screens 10 and 17 offer six personas; screen 1 shows several collections | Hide what is not ready | WF | Closed for phase 1, which has its own wireframe page; the creation screens in ES-06 offer two personas |
| A10 | Links, search, saved items, "Go deeper", ratings and the panel come in the pilot | Drawn on the main screens with no sign of that | Mark them "pilot" on the wireframes; see task M6 | WF | Closed for phase 1: its page leaves these out |
| A11 | Creators preview a chapter before approval | "Preview" opens a player that says "Approved version 1" | Add a "Preview, not approved" banner | WF | Button closed; the player banner is in ES-06, section 11 |
| A12 | Product spec: playback can start on chapter 1 while the rest is made | Same spec, approvals: only the creator can listen before publication | Early playback is for the creator only | Spec | Closed |

## B. Required by the spec, but not drawn

| ID | Missing | Needed for | Status |
| --- | --- | --- | --- |
| B1 | Outline review and approval. Version 1 had it; version 2 lost it | Phase 2 | Described in words in ES-07, section 6; closed when it is approved |
| B2 | Creation step 3: format, length slider, two voices with preview, tone, custom prompt. The button skips to progress | Phase 2 | Described in words in ES-06, section 11; closed when it is approved |
| B3 | Publication approval, including who can listen | Phase 2 | Described in words in ES-07, section 6; closed when it is approved |
| B4 | Source viewer: the page or slide with the passage marked | Phase 2; a simple version in phase 1 | Closed for phase 1 (screen 8). For real pages: described in ES-04, section 10 |
| B5 | Player problems: waiting for audio, part failed to load, access removed, sound blocked, microphone refused | Phase 1 | Closed (screen 10) |
| B6 | Voices panel on the player | Phase 1 | Closed (screens 7 and 14) |
| B7 | Contents of the Chapters and My questions tabs | Phase 1 | Closed (screens 5 and 6) |
| B8 | "Continue from the other device" | Phase 1 | Closed (screen 10) |
| B9 | Second question waiting, and follow-up in progress | Phase 1 | Closed (screen 9) |
| B10 | "Covered later", with a jump to that point | Phase 3 | Described in words in ES-10, section 12; closed when it is approved |
| B11 | Question box when the owner has switched live questions off | Phase 3 | Described in words in ES-10, section 12; closed when it is approved |
| B12 | Sign-in, and empty library and collection | Phase 1 and 2 | Closed for phase 1 (screens 1 and 2). Empty documents: described in ES-04, section 10. The library is in phase 4 |
| B13 | Collection list, share dialog, document inspection, deleting a document | Phase 2 and 4 | Document text and deleting: ES-04, section 10. The rest is in phase 4 |
| B14 | Editing a script line, and resolving a conflict | Phase 2 | Described in words in ES-07, section 6; closed when it is approved |
| B15 | Downloads. Version 1 had buttons; version 2 has none | Phase 4 | Phase 4 |
| B16 | A label saying the **episode** is AI-generated, not only its answers | Phase 1 | Closed |
| B17 | Voices, "Hear the original" and My questions on the phone | Phase 1 | Closed (screens 12 to 14) |
| B18 | Error when the learning goal is empty | Phase 2 | Described in words in ES-06, section 11; closed when it is approved |

## C. Drawn, but not in the spec

| ID | Wireframe shows | Missing from the spec | Proposed answer | Status |
| --- | --- | --- | --- | --- |
| C1 | "Is this what you asked?" when recognition is unsure | No such state in ES-01 or ES-02, and no threshold | Add it to ES-10 before phase 3 | In ES-10, sections 11 and 12, with the threshold in ES-03, section 11; closed when they are approved |
| C2 | "Edit question" while checking | No edit operation | Cancel, then send a new question with the text filled in | Closed |
| C3 | "Part read" documents, selected by default | No list of document states, and no rule for using them | **Decide.** Allow them, after the creator confirms what is missing | Rule closed (D18); screen in ES-04, section 10 |
| C4 | Draft, being made, needs you, in review, approved, source updated | Episode states are never listed | Define three separate sets: making, approval, listening | Closed |
| C5 | "Who does what so far" on the panel | Not specified | Keep for the panel trial; every entry needs a citation | Phase 4 |
| C6 | "Needs an owner", "Being written", "Ready for version 2" on Insights | No records for gaps or owners | Define in ES-12 | Phase 4, in ES-12 |
| C7 | "People who asked are told, without showing who they are" | The log must keep a private link to the asker | Define in ES-08 and ES-12 | Phases 3 and 4, in ES-08 and ES-12 |
| C8 | "Stop" while a podcast is being made | No cancel call for episodes | Define in ES-06 | In ES-06, section 8; closed when it is approved |

## D. Unclear in both

| ID | Question | Proposed answer | Status |
| --- | --- | --- | --- |
| D-1 | Who speaks the listener's question when the episode is replayed? | First answer: nobody. Changed on 2026-12-30: a host says it aloud before the answer (D22) | Closed |
| D-2 | When version 2 is published, what happens to a listener's version 1 copy? | **Decide.** They keep it and are offered version 2. Questions are not moved across | Closed |
| D-3 | Is audio made before or after script approval? | **Decide.** Before, so the reviewer can listen. An edit renders only that line again | Closed |
| D-4 | What if the Standard length is above a persona's maximum? Risk and control allows 11 minutes; Standard is 17 | Preselect the smaller one | Closed |
| D-5 | Two typed questions after the same sentence: which plays first? | The one asked first (ES-02, 7.3) | Closed |

## E. The specs disagree with each other

| ID | Issue | Proposed answer | Status |
| --- | --- | --- | --- |
| E1 | The product spec and ES-02 use different addresses for the playlist, and different event shapes | ES-02 wins; remove the API detail from the product spec | Closed |
| E2 | ES-02 lists "question or acknowledgement" as one inserted item; the product spec says "question" | Use acknowledgement, answer, bridge, to match D-1 | Closed |
| E3 | The product spec names two audio elements; ES-01 leaves the method to proof B | ES-01 wins | Closed |
| E4 | The product spec's speech interface takes a speed; ES-03 always renders at normal speed | ES-03 wins | Closed |

## F. Found while writing ES-04 to ES-07 and ES-10

Added 2026-12-31. Each answer is what the new specs use. It is approved when they are.

| ID | Issue | Answer used |
| --- | --- | --- |
| F1 | The product spec names Docling and pgvector. Neither is needed at this size, and both make the first start harder | Small readers and our own comparison (D33, D34) |
| F2 | The product spec's API makes `POST /documents` for a file or a link. Links are planned for M10.4 | Files only now, added to a collection |
| F3 | Must-have list: one collection (also D5). Same spec, Collections: many | One is shown. The tables allow many |
| F4 | The outline is approved before audio. The product spec's approvals say the creator "can preview a chapter once it is verified", and also that listeners need all three approvals | Preview is only for the owner and reviewers, with a banner |
| F5 | "Delete the clip after transcription" in the product spec, "after the text is accepted" in M9.6 | The earlier of the two (D40) |
| F6 | `publish_if_ready` publishes an episode when its audio is ready. The product spec needs a person's approval first | Only hand-written samples publish themselves |
| F7 | A finished chapter file cannot change, but editing one line needs a new one | The file's key also has a hash of the chapter's lines (data model, section 3) |
| F8 | ES-01 rule 8 sends one question at a time. ES-02 allows three waiting on a copy | Both stand: the player sends one, and a second device may send its own |
| F9 | Every audio line must be said without guessing (ES-03). Real documents are full of unknown names | The creator says how to pronounce them, once for each collection (ES-06, section 7) |
| F10 | At 9 minutes, chapters of 5 to 8 minutes are impossible | Two shorter chapters |
