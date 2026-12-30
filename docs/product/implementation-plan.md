# Interactive document podcast: implementation plan

> Copy taken 2026-12-30 (revision 18). Edit the [original document](https://claude.ai/artifact/JGfh437te2xWN3AskFm2wG), not this file.

Dec 30, 2026 · Manav Gupta

Build the listening experience first, and prove its two riskiest parts, local speech and live insertion, before any other product code. The plan and decisions D4 to D12 were approved on December 30, 2026. D1 to D3 are still open, and D1 blocks the proofs.

## Decisions for you

Three are open, because the documents do not settle them. Nine are approved.

### Open

| ID | Question | Why it blocks | My suggestion |
| --- | --- | --- | --- |
| D1 | Where will the proofs run, and on what hardware? | Speech speed and answer time depend on it | A machine outside the company network, using public AIDLC documents. Measure on CPU first, then one GPU |
| D2 | Which language model is allowed for phases 2 and 3? | Script quality, answer speed and where text may be sent | One hosted model behind an adapter, on public documents only until it is approved for internal ones |
| D3 | Who approves an episode, and who builds this? | Review screens and the size of each phase | Name one subject expert for the first episode; I give no dates until the team is known |

### Approved

| ID | Decision | What the other choice would have meant |
| --- | --- | --- |
| D4 | Build from the current product spec, not the older copy in the handoff | The accepted review fixes would have to be made again |
| D5 | First release: one collection, two hosts, two personas. Everything else waits for the pilot | A wider first release delays proof of the live question experience |
| D6 | Every answer joins the listener’s copy, with one-tap removal. “Just answer” and “adapt the remainder” come later | Each extra mode adds states to build and test |
| D7 | Panels stay a pilot trial, but data and contracts support up to four speakers from the start | Building panels first adds writing and voice work before the basics are proven |
| D8 | Track outline, script and publication approval separately. One person may give the last two in the prototype | A single approval hides what the reviewer actually checked |
| D9 | Make the learning goal a required field when creating a podcast | Without it, the outline can only aim at a topic |
| D10 | Rename Technical to Engineering and Executive to Leadership | Keep the old names in both the spec and the screens |
| D11 | Split navigation into Listen, Studio and Insights, shown by role | Learners would see creation tools they cannot use |
| D12 | Keep engineering specs in the code repository. The product spec stays in its current doc | Copies drift apart, which has already happened once |

## Baseline

The spec inside the handoff is an earlier version. It lacks the changes made after the technical review: failure states, the dropped-condition check, two worker pools, stable positions, unreviewed-answer labels, the Architecture persona and the panel format. This plan uses the [current product spec](https://claude.ai/artifact/8Vr2YSXYARqStz6AhcJKPT).

| Source | How the plan uses it |
| --- | --- |
| Current product spec | Authority for what the product does |
| Technical assessment | Accepted points are already in the spec; its latency split and scores are not evidence |
| UX assessment | Mostly accepted; see Design changes |
| Original wireframes | Kept for comparison as version 1 |
| Revised design board | Direction for layout and look; its data is made up |

### Conflicts settled here

- **Shortening later segments.** The older spec allows it in the prototype. The current spec defers it, and so does this plan.
- **Position of a question.** The assessment stores an audio file and sample position. This plan stores segment version, sentence and word, because audio positions change with the voice.
- **Playlist items.** The assessment’s data diagram points them at audio files. This plan points them at segments, so a voice change does not rewrite the playlist.
- **Number of speakers.** The older spec allows two; the panel needs four. Speakers become a list everywhere, and phases 1 to 3 use two.

## Phases

Every phase ends with a working demo and a gate you sign off.

![Five phases, each ending at a gate, with two proofs first](images/phases.png)

Phase 0: Two proofs · Local speech pipeline and live insertion, built as throwaway code\
Both proofs pass, or you approve a fallback\
Phase 1: Player foundation · Real player, listener copies, stable positions and recovery. Canned answers, no language model\
20 inserts, a restart and a second device leave the episode intact\
Phase 2: Grounded episodes · Upload, claims, outline, script, checks, expert review and audio\
A 45-minute episode with every factual line supported and no exception dropped\
Phase 3: Live questions · Typed first, then spoken. Answered, not covered, delayed and failed\
Answer-time targets hold while an episode generates; no invented answers in the test set\
Phase 4: AIDLC pilot · Many collections, links, downloads, all personas, insights and the panel trial\
Learning results and security approval support going further\
Later · Adapted episodes, learning paths and more languages

Phases 1 and 2 can overlap if two people or teams are available, because phase 1 uses hand-written content. Phase 3 needs both. Internal documents stay out until the models and hosting are approved for them.

## Phase 0: two proofs

The proofs answer two questions: can local voices carry a 45-minute episode, and can an answer be inserted without the listener noticing a seam? The pass rules are proposed targets, not measured results.

### Proof A: local speech

Render a hand-written, two-host, 45-minute script from public AIDLC material. Use Kokoro with the network switched off and no commercial keys.

| Measure | Pass rule |
| --- | --- |
| Speed | Renders at least 3 times faster than it plays, on the hardware chosen in D1 |
| First audio for a one-sentence answer | Within 1 second on a warm model |
| Word timing | Highlighted word within 150 ms of the audio in 95% of samples |
| Words spoken | Transcribed back, no sentence loses or changes a fact in a 100-sentence sample |
| Acronyms | 48 of 50 AIDLC terms correct, with a pronunciation list |
| Listening quality | At least 7 of 10 listeners would finish the episode; compare blind with one commercial voice, public text only |

**If it fails:** try a second open model or a separate word aligner. After that, bring you a choice between lower quality and an approved hosted voice.

### Proof B: live insertion

Play a five-minute fixed playlist in Chrome, Edge, Safari and Firefox. Ask at 0:30, insert a pre-made answer and resume.

| Measure | Pass rule |
| --- | --- |
| Seams | Listeners cannot pick out segment joins better than by chance |
| Position | After 20 inserts, seek, highlight and total time are all correct |
| Speed | Works at 0.75x, 1x, 1.5x and 2x with natural pitch |
| Background tab and locked phone | Playback continues, or the limit is written down and accepted |
| Refresh during an insert | Returns to the same word, with one copy of the answer |

**If it fails:** test one audio stream assembled on the server in place of two browser audio elements. The segment design stays the same.

Code from both proofs is thrown away. The findings, test audio and measurements are kept.

## Engineering specs

Twelve specs cover the product, and only the first three are written now. Each of the others is written and approved just before its phase, so it can use what the earlier phase taught us.

| ID | Spec | Covers | Needs | Phase |
| --- | --- | --- | --- | --- |
| ES-01 | Playback (PLY) | Player, timer, timeline, transcript sync, seek, speed, accessibility | ES-02 | 1 |
| ES-02 | Playlists and branches (BRN) | Segments, versions, positions, inserts, undo, conflicts | None | 1 |
| ES-03 | Speech (SPK) | Provider contract, voices, normalization, timings, caching; speech-to-text in phase 3 | None | 1 and 3 |
| ES-04 | Documents (DOC) | Upload, parsing, quality report, versions, search | None | 2 |
| ES-05 | Grounding (GRD) | Claims, conditions, citations, checks, conflicts | ES-04 | 2 |
| ES-06 | Episodes (EPI) | Goal, persona, length limit, outline, chapters, script, progress | ES-03, ES-05 | 2 |
| ES-07 | Review (REV) | Three approvals, line edits, re-check, immutable versions | ES-06 | 2, then 4 |
| ES-08 | Access and data (SEC) | Sign-in, permissions on derived content, retention, deletion | None | 1 to 4 |
| ES-09 | Evaluation and operations (OPS) | Test sets, tracing, job recovery, two worker pools | None | 1 to 4 |
| ES-10 | Live questions (ASK) | States, retrieval, answers, abstaining, follow-ups | ES-02 to ES-05 | 3 |
| ES-11 | Library (LIB) | Many collections, sharing, linked documents, link cards, downloads | ES-04, ES-08 | 4 |
| ES-12 | Learning (LRN) | All personas, panel, knowledge checks, insights | ES-06, ES-10 | 4 |

Each spec has the same parts: purpose, exclusions, numbered requirements, data contracts, states, failure cases, and a test for every requirement. A requirement without a test is not approved.

## First requirements

These are the core requirements for phase 1, plus the live question rules that phase 1 must not block. The full specs will add to them.

| ID | Requirement | Test |
| --- | --- | --- |
| PLY-001 | Play, pause, seek, speed and chapter jump work by keyboard and screen reader | Browser and accessibility test |
| PLY-002 | The highlighted word stays within 150 ms of the audio at every speed | Timing test |
| PLY-003 | Selecting a word starts playback at that word | Browser test |
| PLY-004 | Total time shows the original length and time added by questions separately | Browser test |
| PLY-005 | The episode keeps playing if any question service is down | Fault test |
| BRN-001 | A published version never changes; a promoted answer creates a new version | Database rule and test |
| BRN-002 | A position is a segment version, sentence and word, and survives inserts and voice changes | Property test |
| BRN-003 | An insert commits completely or not at all, and never points to missing audio | Crash test at each step |
| BRN-004 | A repeated request ID never creates a second question or answer | Retry test |
| BRN-005 | A change based on an old branch version is refused, and the player reloads | Two-device test |
| BRN-006 | Removing an answer restores the original order; follow-ups go with it after a warning | Round-trip test |
| SPK-001 | Everything works with no commercial speech key and no outside network | Offline run |
| SPK-002 | A provider returns audio, word timings, the text it spoke, model version and checksum | Contract test for every adapter |
| SPK-003 | Changing one speaker’s voice re-renders only that speaker’s lines | Cache test |
| SPK-004 | The system never switches to a commercial provider by itself | Fault test |
| ASK-001 | Unchecked text never reaches the speech engine | Negative test |
| ASK-002 | Every question ends as answered, not covered, cancelled or failed; none is left pending | State test |
| ASK-003 | A deferred answer lands where the question was asked, even after a seek | Browser test |
| ASK-004 | Every live answer is labelled as not expert-reviewed, on screen and in downloads | Content test |

## Design changes

The UX review is right that version 1 looked like document management with a player attached. The [version 2 wireframes](https://claude.ai/artifact/Sw4t7oVk5N26WYVAVc7kf7) put listening first and add the missing question, progress, review and mobile screens.

| Recommendation | Decision | Reason |
| --- | --- | --- |
| Player controls and question box always in reach | Accept | It is the core experience |
| States for recording, checking, not covered, delayed and failed | Accept | They match the states in the spec |
| Separate generation, review and listening status | Accept | One label cannot say all three |
| Goal-led creation with an advanced option | Accept | Most creators need few choices |
| Script review with a missing-exception warning | Accept | It shows the reviewer the most costly kind of error |
| Mobile web layouts | Accept | Many people will listen on a phone; native apps stay out |
| Timeline marks for questions | Change | The board draws 0:41 far too wide. Version 2 shows the chapter at a readable scale above the whole episode |
| Board colours | Change | Its green and amber are too light for small text (3.7:1 and 3.2:1 on white, against a 4.5:1 minimum). Version 2 uses darker shades |
| “AI-verified against sources” | Change | It sounds like a guarantee. Version 2 says “Checked against sources by AI. Not expert-reviewed” |
| Recommendations, saved items, transcript search | Defer to phase 4 | Useful, but they prove nothing new |
| Dark listening mode, learning paths, version comparison | Defer until after the pilot | No evidence of need yet |

The wireframes have not been tested with users or for accessibility. Test the player with five developers before phase 1 ends.

## Code structure and working method

One application with clear internal modules, one database and two worker pools. There is no Kubernetes, message broker or separate vector database unless measurements call for one.

```text
interactive-podcast/
  docs/
    product/          dated copy of the product spec, which is edited in its doc
    specs/            ES-01 to ES-12
    decisions/        log of approved and open decisions
    proofs/           phase 0 findings and measurements
  web/                Next.js player, studio and insights
  api/
    playback/         playlists, branches, positions
    documents/        upload, parsing, search
    grounding/        claims and checks
    episodes/         outline, chapters, scripts, review
    questions/        live question states and answers
    providers/        speech, transcription and language adapters
    access/           sign-in, permissions, retention
  workers/
    background/       parsing, scripts, bulk audio
    live/             questions only
  evaluation/         test documents, questions and expected results
  compose.yaml        runs everything on one machine
```

### How each piece of work runs

1. Write the spec with numbered requirements, and get it approved.
2. Write the tests from the requirements, and see them fail.
3. Build in small pull requests, each naming the requirement IDs it meets.
4. A person reviews every merge. An agent may write code but may not approve it.
5. Demo the phase against its gate, then update the spec with what changed.

Grounding tests use a fixed set of public documents with planted exceptions, conflicts, false facts and hostile instructions. The set is built in phase 1, before the code it will judge.

## Risks and next steps

| Risk | Early sign | Response |
| --- | --- | --- |
| Local voices tire listeners over 45 minutes | Proof A listening test | Second open model, shorter episodes, or an approved hosted voice |
| Verified answers take longer than 8 seconds | Phase 3 load test; rough check in proof A | Resume the episode and insert the answer later, as the spec allows |
| Checks miss a dropped exception | Planted exceptions in the test set | Expert review stays mandatory; no publishing on automatic checks alone |
| Scope grows before the core works | Work without a requirement ID | New ideas go to phase 4 unless you move them |
| An existing product is good enough | Same documents and questions tried in NotebookLM | Do this during phase 0, before phase 1 spending |

### After approval

1. Update the product spec with the decisions, including the new persona names and the learning goal.
2. Create the repository and its first decision records.
3. Write ES-01, ES-02 and ES-03 for your approval.
4. Run proofs A and B, and bring you the results before phase 1.

Phase 1 does not start on this approval. It starts when you accept the proof results and the three specs.
