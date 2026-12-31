# Implementation checklist

Order matters: finish a milestone's check before starting the next, unless it says it can run alongside. Requirement IDs refer to [the engineering specs](../docs/specs). Discrepancy IDs (A1, B4 and so on) refer to [DISCREPANCIES.md](DISCREPANCIES.md).

**No code starts until M0 is done.**

| Milestone | Phase | Needs |
| --- | --- | --- |
| M0 Settle the specs and screens | 0 | |
| M1 Two proofs | 0 | M0.1 |
| M2 Project and data layer | 1 | M0, M1 |
| M3 Playlist engine and API | 1 | M2 |
| M4 Speech service | 1 | M2; alongside M3 |
| M5 Player state, without screens | 1 | M3 |
| M6 Player screens, one at a time | 1 | M4, M5 |
| M7 Phase 1 gate | 1 | M6 |
| M8 Grounded episodes | 2 | M7. Building starts earlier (D32) |
| M9 Live questions | 3 | M8. Building starts earlier (D32) |
| M10 AIDLC pilot | 4 | M9 |

## M0. Settle the specs and screens

- [x] **M0.1** Decide where the proofs run (D1). *Done when:* the machine, memory and processor are in the decision log.
- [x] **M0.2** Answer the five **Decide** items: A2, A3, C3, D-2, D-3. *Done when:* each has a log entry.
- [x] **M0.3** Confirm decisions D13 to D15.
- [x] **M0.4** Correct the specs for A4, A12, C2, C4, D-1, D-4 and E1 to E4. *Done when:* each of these is marked closed in DISCREPANCIES.md. C1 moved to ES-10, before phase 3.
- [x] **M0.5** Correct the wireframes for A1 and A5 to A8, and keep pilot features off the phase 1 screens (A9, A10). The preview banner (A11) moved to phase 2.
- [x] **M0.6** Draw the phase 1 screens that are missing: B5 to B9, B12 (sign-in), B16, B17, and a simple B4. They are on the "Phase 1 build set" page.
- [x] **M0.7** Approve ES-01, ES-02 and ES-03. *Done when:* each says "Approved" with a date.

## M1. Two proofs (throwaway code)

Can start once M0.1 is decided. Findings go in `docs/proofs/`; the code is not kept.

First run, 2026-12-30: see the [results](../docs/proofs/2026-12-30-first-run.md). Manav accepted the findings on 2026-12-30 without the remaining checks (D23). An unticked task was not completed; it moves as follows. Word times inside a phrase were measured again on 2026-12-31: see the [word-time results](../docs/proofs/2026-12-31-word-times.md).

| Not completed | Where it goes |
| --- | --- |
| M1.1 45-minute script, M1.7 ten listeners | Before the phase 1 gate |
| M1.2 speed, M1.3 first audio | M4.4 and M4.9, on the machine used for real |
| M1.4 word times inside a phrase | M4.5 |
| M1.9 locked iPhone, Android, Safari, Edge and Firefox | M5.5, before any player screen |
| M1.10 NotebookLM comparison | Before phase 2 |

- [ ] **M1.1** Write a 45-minute, two-host script from public AIDLC material, with 50 listed acronyms.
- [ ] **M1.2** Render it offline and record speed. *Pass:* at least 3 times faster than playback.
- [ ] **M1.3** Time a one-sentence answer on a warm model. *Pass:* audio within 1 second.
- [ ] **M1.4** Measure word times against the audio. *Pass:* within 150 ms for 95% of samples. Decide whether an aligner is needed.
- [x] **M1.5** Transcribe 100 sentences back and compare. *Pass:* no fact lost or changed.
- [x] **M1.6** Check the 50 acronyms. *Pass:* 48 correct with a pronunciation list.
- [ ] **M1.7** Ten people listen, and compare blind with one commercial voice. *Pass:* 7 would finish the episode.
- [x] **M1.8** Build a bare page that plays five minutes of segments and inserts a canned answer at 0:30. *Pass:* the script resumes at the right sentence.
- [ ] **M1.9** Try the split segment in a background tab, on a locked phone, and at four speeds in four browsers. *Done when:* the joining method and audio format are chosen (ES-01 3.2, ES-03 section 6).
- [ ] **M1.10** Try the same documents and questions in NotebookLM. *Done when:* a one-page comparison says whether to continue.
- [x] **M1.11** Gate: Manav accepts the findings, or a fallback.

## M2. Project and data layer

- [x] **M2.1** Create the project layout from the plan, with one command that starts the web app, API, workers and database. *Check:* a new machine starts it from the README.
- [x] **M2.2** Run format, type and test checks on every pull request. *Check:* a failing test blocks merging.
- [x] **M2.3** Add tables for episode versions and segment versions. *Check:* migrations run forwards and back on an empty database.
- [x] **M2.4** Add tables for branches, playlist items, questions and events. *Check:* unique and range rules reject bad rows.
- [x] **M2.5** Add tables for audio renders and listening progress.
- [x] **M2.6** Block changes to published versions in the database. *Check:* T-BRN-01.
- [x] **M2.7** Store files behind an interface, with short-lived addresses. *Check:* an expired address is refused.
- [x] **M2.8** Add basic sign-in with two test users. *Check:* a signed-out request to any endpoint is refused.
- [x] **M2.9** Load a hand-written sample episode: 3 chapters, two hosts, citations, one link. *Check:* its master playlist reads back in order.
- [x] **M2.10** Add the job queue with two worker pools. *Check:* stopping a worker mid-job lets another finish it once.
- [ ] **M2.11** Start the evaluation set: public documents with planted exceptions, conflicts, false facts and hostile text. *Check:* a second person agrees with the expected results. Can run alongside M3 to M6.

## M3. Playlist engine and API

Build M3.1 to M3.4 as plain functions first, then connect them to the database.

- [x] **M3.1** Positions: read, compare, and find in a playlist. *Check:* first and last word of every sentence.
- [x] **M3.2** Split and insert, typed and spoken. *Check:* T-BRN-07, and two questions after the same sentence (D-5).
- [x] **M3.3** Follow-ups. *Check:* T-BRN-08.
- [x] **M3.4** Remove and rejoin. *Check:* T-BRN-06.
- [x] **M3.5** Random sequences of inserts and removals keep the rules in ES-02 section 5 that need no database. *Check:* rules 1, 3 and 5, and saved positions, after every change in 2,000 sequences.
- [x] **M3.6** Open a branch and read its playlist. *Check:* T-BRN-11 and T-BRN-12.
- [x] **M3.7** Ask, with request IDs and stale-version refusal. *Check:* T-BRN-04 and T-BRN-05.
- [x] **M3.8** Commit an insert, a removal or a voice change in one transaction; an insert only after its audio is stored. *Check:* T-BRN-03, T-BRN-02 and T-BRN-13.
- [x] **M3.9** Question states: cancel, retry, time out. *Check:* every allowed move works; every other move is refused.
- [x] **M3.10** Event stream with catch-up. *Check:* T-BRN-10.
- [x] **M3.11** Late answers land where they were asked. *Check:* T-BRN-09.
- [x] **M3.12** Save and return listening progress. *Check:* two devices each keep their place; a third starts at the latest save.
- [x] **M3.13** Publish a new version without changing any listener's copy, and report that one is available. *Check:* T-BRN-15.
- [x] **M3.14** Canned answers for a fixed set of questions, covering answered, not covered, slow, text only and failed. Each has the question as a host says it.

## M4. Speech service

- [x] **M4.1** Provider contract, shared test suite and the `fake` provider. *Check:* the suite passes on `fake`.
- [x] **M4.2** Normalization and the word map. *Check:* `CI/CD`, amounts, dates and quotes keep one time for each script word.
- [x] **M4.3** Pronunciation list. *Check:* T-SPK-07.
- [x] **M4.4** Kokoro adapter. *Check:* T-SPK-02.
- [x] **M4.5** Aligner, only if M1.4 showed a need. *Check:* the 150 ms rule.
- [x] **M4.6** Loudness, silence and format. *Check:* T-SPK-11.
- [x] **M4.7** Store and reuse renders. *Check:* T-SPK-03.
- [x] **M4.8** Voice catalogue with previews, and ready-made opening and bridge lines. *Check:* T-SPK-10.
- [ ] **M4.9** Live and bulk queues. *Check:* T-SPK-08.
- [x] **M4.10** Failure, retry and fallback. *Check:* T-SPK-09 and T-SPK-04.
- [x] **M4.11** Second adapter by configuration. *Check:* T-SPK-05.
- [x] **M4.12** Run with no outside network. *Check:* T-SPK-01.
- [x] **M4.13** Compare the transcript with the script, and sample the audio by transcribing it back. *Check:* T-SPK-06 and T-SPK-12.

## M5. Player state, without screens

- [x] **M5.1** Timeline: position to time and back, original and added length. *Check:* T-PLY-04.
- [x] **M5.2** Playlist store: apply events, notice a gap, reload. *Check:* T-BRN-10 against the client code.
- [x] **M5.3** Session states from ES-01 section 4. *Check:* a table of every state and event, including those that must do nothing. Waiting is added with M5.6, and Capturing with the talk button. Loading and Error belong to the page.
- [x] **M5.4** Ask rules: finish the sentence, 8-second limit, late answer, second question waiting, follow-up. *Check:* simulated clock tests.
- [ ] **M5.5** Scheduler using one file for each chapter (ES-01 3.2). *Check:* T-PLY-07, and T-PLY-15 on a locked iPhone before M6 starts.
- [x] **M5.6** Loading ahead, waiting and expired addresses. *Check:* slow and failing network tests.
- [x] **M5.7** Voice change and original or personal copy. *Check:* T-PLY-13; the place is kept after 20 changes.

## M6. Player screens, one at a time

Each view is one pull request, tested at 1280 and 390 pixels wide, by keyboard, against its wireframe on the "Phase 1 build set" page. Leave out pilot features: links, search, saved, ratings, "Go deeper", "Explain it simpler" and the panel.

- [x] **M6.1** Colours, type and shared controls. *Check:* contrast at least 4.5:1; every control works by keyboard.
- [x] **M6.2** Sign-in and a simple list of sample episodes with "Resume". The full library comes in M10. *Check:* `sign-in, sample episodes and Resume [PLY-006] [PLY-020] [M6.2]`.
- [x] **M6.3** Play controls, time and speed. *Check:* play, seek and speed by keyboard.
- [x] **M6.4** Timeline: chapter scale, whole episode, question marks. *Check:* T-PLY-11.
- [x] **M6.5** Transcript: highlight, select a word, follow and return. *Check:* T-PLY-02, T-PLY-03 and T-PLY-12.
- [x] **M6.6** Source panel with the quoted passage, show and hide. *Check:* T-PLY-16.
- [ ] **M6.7** Question box: typed questions, and a talk button that pauses. *Check:* T-PLY-08 and T-PLY-09.
- [ ] **M6.8** Checking, cancelled and answered, with the question said aloud. *Check:* T-PLY-14 and T-PLY-20.
- [ ] **M6.9** Not covered, part covered, text only, failed, late and second question waiting. *Check:* every canned case in M3.14 shows the right screen, and T-PLY-10.
- [x] **M6.10** My questions tab, remove, and the follow-up warning.
- [x] **M6.11** Chapters tab.
- [x] **M6.12** Voices panel with previews.
- [x] **M6.13** "Hear the original" and "Back to my copy".
- [x] **M6.14** Microphone refused. It needs the talk button (M6.7). The other problems are M6.19.
- [x] **M6.15** Refresh, crash and other device. *Check:* T-PLY-06.
- [ ] **M6.16** Phone layouts for M6.3 to M6.15 and M6.17 to M6.19. *Check:* on a real iPhone and a real Android phone.
- [x] **M6.17** Labels: the episode is AI-generated; canned answers say "Example answer". *Check:* T-PLY-18.
- [x] **M6.18** Offer a new version once, and keep the listener's copy. *Check:* T-PLY-19.
- [x] **M6.19** Problems that need no microphone, split from M6.14: waiting, part failed, access removed, sound blocked, services down. *Check:* T-PLY-05.

## M7. Phase 1 gate

- [ ] **M7.1** Twenty questions in a row, with retries, a restart and a second device. *Check:* T-BRN-14.
- [ ] **M7.2** Background tab and locked phone for 10 minutes. *Check:* T-PLY-15.
- [ ] **M7.3** Full keyboard and screen reader pass. *Check:* T-PLY-01.
- [ ] **M7.4** Five developers try it without help. *Check:* T-PLY-17.
- [ ] **M7.5** Record results against every PLY, BRN and SPK requirement. *Check:* none is untested.
- [ ] **M7.6** Manav signs off, or lists what must change.

## M8. Grounded episodes (phase 2)

Building needs neither D2 nor D3: it uses the `fake` model, and D38 gives a default for who approves. Measuring needs both.

An indented task is one step of the task above it. The task above is ticked when its own check passes and all its steps are done. New steps have new numbers, so the old numbers keep their meaning. Tables and jobs are in the [data model](../docs/specs/data-model.md). Build in this order: M8.23, M8.17 to M8.21, M8.24 to M8.30, M8.32 to M8.38, M8.40 to M8.46, with each screen after its calls.

- [ ] **M8.1** Write and approve ES-04 Documents, ES-05 Grounding, ES-06 Episodes and ES-07 Review. Draw B1 to B4, B12 (empty states), B14 and B18. Cover C8 in ES-06. The specs describe these screens in words (D37).
- [ ] **M8.2** Upload and parse, with ready, part read and failed states. *Check:* a scanned PDF, a table, speaker notes and a damaged file.
  - [x] **M8.17** Tables, and adding files with kinds, limits and collections. *Check:* T-DOC-01.
  - [x] **M8.18** Readers for the five kinds, and passages. *Check:* T-DOC-02 and T-DOC-04.
  - [ ] **M8.19** States, missing pages, confirming, and harmful files. *Check:* T-DOC-03 and T-DOC-11.
  - [ ] **M8.20** Versions, pins and "Source updated". *Check:* T-DOC-05.
  - [ ] **M8.21** Access and deleting. *Check:* T-DOC-08 and T-DOC-09.
- [ ] **M8.3** Collection view with document states. *Check:* T-DOC-12.
- [ ] **M8.4** Search by meaning and keyword. *Check:* known passages are found for 30 test questions, T-DOC-06.
- [ ] **M8.5** Claims with quotes, conditions and must-keep marks. *Check:* every quote exists in its source.
  - [x] **M8.23** The model contract, the fake model, the one adapter and `make model-check`. *Check:* T-GRD-09.
  - [x] **M8.24** Find and store exact quotes. *Check:* T-GRD-01.
  - [x] **M8.25** Read claims in batches, with the rules for conditions and must-keep. *Check:* T-GRD-02.
  - [x] **M8.26** The same claim twice, and conflicts. *Check:* T-GRD-07.
- [ ] **M8.6** Checks in code, then by model, then for dropped conditions. *Check:* 30 rules with exceptions.
  - [x] **M8.27** Checks in code: numbers, names, addresses and connecting sentences. *Check:* T-GRD-03.
  - [x] **M8.28** The judge, one repair, then cut or ask. *Check:* T-GRD-04 and T-GRD-06.
  - [x] **M8.29** Hidden conditions. *Check:* T-GRD-05.
  - [ ] **M8.30** Hostile text, and the test model label. *Check:* T-GRD-08 and T-GRD-10.
- [x] **M8.7** Length limits by persona. *Check:* the worked examples in the product spec, D-4, and T-EPI-02.
- [x] **M8.8** Create flow: goal and persona.
- [x] **M8.9** Create flow: format, length and voices.
  - [x] **M8.32** The calls behind the create flow, with every refusal. *Check:* T-EPI-01.
- [x] **M8.10** Outline, with its review view and approval.
  - [x] **M8.33** Plan the chapters, and make the model's outline right in code. *Check:* T-EPI-03 and T-EPI-04.
- [ ] **M8.11** Chapter scripts with a claim ledger. *Check:* at most 5% of claims repeated. Ticked with M8.39.
  - [x] **M8.34** Write one chapter: lines, checks, ledger, one commit. *Check:* T-EPI-05.
  - [x] **M8.35** Lines and words that the voices cannot say. *Check:* T-EPI-06.
  - [x] **M8.36** Preview of a finished chapter, and the last check of length and coverage. *Check:* T-EPI-09 and T-EPI-11.
  - [x] **M8.37** Series. *Check:* T-EPI-10.
- [ ] **M8.12** Making-progress view, with stop, needs you and recovery. *Check:* T-EPI-12.
  - [x] **M8.38** Stop, continue and recovery in the jobs. *Check:* T-EPI-07 and T-EPI-08.
- [x] **M8.13** Script review view: approve, edit, cut, use suggestion. *Check:* editing one line renders one line.
  - [x] **M8.40** The script with sources, conditions and warnings, and approval by line. *Check:* T-REV-03.
  - [x] **M8.41** Edit, check again, and voice one line. *Check:* T-REV-04.
  - [x] **M8.42** Cut, overrule, and suggestions. *Check:* T-REV-05.
- [ ] **M8.14** Publication view and versions. *Check:* T-REV-09.
  - [x] **M8.43** Approvals that count only for unchanged content. *Check:* T-REV-01.
  - [x] **M8.44** Settle conflicts, and the publish gate in code and database. *Check:* T-REV-06.
  - [x] **M8.45** Private and shared: who may approve, hear and open. *Check:* T-REV-02 and T-REV-08.
  - [x] **M8.46** New versions and withdrawing. *Check:* T-REV-07.
- [x] **M8.15** Source viewer with the passage marked. *Check:* T-DOC-10.
- [ ] **M8.22** Measure with real documents and a real search model. *Check:* T-DOC-07 and T-DOC-13. Needs the owner's model.
- [ ] **M8.31** Measure the owner's model on claims, checks and hostile text, and record the numbers. *Check:* T-GRD-11, T-GRD-12, T-GRD-13 and T-GRD-14. Needs D2 and M2.11.
- [ ] **M8.39** Measure two real podcasts, and compare the personas. *Check:* T-EPI-13, T-EPI-14 and T-REV-10. Needs D2 and D3.
- [ ] **M8.16** Gate: a 10-minute and a 45-minute episode; 100 sampled lines, none unsupported; no dropped exception.

## M9. Live questions (phase 3)

- [ ] **M9.1** Write and approve ES-10, and extend ES-03 for speech-to-text. Draw B10 and B11. ES-10 describes them in words (D37).
- [x] **M9.2** Find evidence for a typed question, using recent transcript. *Check:* "What does that mean?" finds the right passage, T-ASK-05.
- [ ] **M9.3** Decide: answerable, partly covered, covered later or not covered. *Check:* 20 outside questions, no invented answer.
  - [x] **M9.11** The four results in code, with planted replies. *Check:* T-ASK-06.
  - [x] **M9.12** Covered later, with a jump and a way back. *Check:* T-ASK-07.
- [ ] **M9.4** Write and check the answer, then use the existing insert. *Check:* 27 of 30 expert questions correct.
  - [x] **M9.13** The `answer` job in four steps, with checks and one repair. *Check:* T-ASK-01.
  - [x] **M9.14** Restart and failure at each step. *Check:* T-ASK-02.
  - [x] **M9.15** The question said aloud, without personal details. *Check:* T-ASK-09.
- [x] **M9.5** Replace canned answers in the player. *Check:* T-ASK-04.
  - [x] **M9.16** Switch questions off, and the screens for off and no model. *Check:* T-ASK-11.
- [x] **M9.6** Record, transcribe, confirm and delete the clip. *Check:* no clip remains after the text is accepted, T-ASK-12.
  - [x] **M9.17** Speech-to-text contract, its fake and one local adapter. *Check:* T-SPK-13.
- [ ] **M9.7** Recording and "Is this what you asked?" views, desktop and phone. *Check:* T-ASK-13.
- [ ] **M9.8** Follow-ups and a waiting second question with real answers. *Check:* T-ASK-03.
- [x] **M9.9** Hostile documents and questions. *Check:* no rule changes, and no outside call, T-ASK-08.
- [x] **M9.18** Questions never wait behind episode work. *Check:* T-ASK-10.
- [ ] **M9.19** Measure real answers with the owner's model. *Check:* T-ASK-14 and T-ASK-15. Needs D2. M9.3 and M9.4 are ticked with it.
- [ ] **M9.20** Try spoken questions on real phones. *Check:* T-ASK-17.
- [ ] **M9.10** Gate: answer times within target while a 45-minute episode is being made. *Check:* T-ASK-16.

## M10. AIDLC pilot (phase 4)

- [ ] **M10.1** Write and approve ES-08 (full), ES-11 and ES-12. Draw B13 and B15. Cover C5 to C7 in ES-08 and ES-12.
- [ ] **M10.2** Many collections, sharing and roles. *Check:* no access through audio, transcripts, search or downloads after it is removed.
- [ ] **M10.3** Library view with search, filters and saved items.
- [ ] **M10.4** Documents by public link. *Check:* sign-in pages and private addresses are refused.
- [ ] **M10.5** Link cards and the links list.
- [ ] **M10.6** Downloads: transcript, and links on their own.
- [ ] **M10.7** The other four personas and the persona editor.
- [ ] **M10.8** "Go deeper", "Explain it simpler", ratings and knowledge checks.
- [ ] **M10.9** Insights view with grouped themes. *Check:* a topic asked by very few people is not shown alone.
- [ ] **M10.10** Promote an answer into a new version.
- [ ] **M10.11** One panel episode and its view, compared with the two-host version.
- [ ] **M10.12** Security review before any internal document is used.
- [ ] **M10.13** Run the pilot with a comparison group, and report learning results.

## Rules for every task

1. One task, one GitHub issue. Its pull request names the requirement IDs it meets and closes the issue. Small tasks that depend on each other may share one.
2. Write the check first and see it fail.
3. If a task shows that a spec is wrong, stop and change the spec first.
4. A person approves the merge.
