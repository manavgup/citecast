# ES-01: Playback

| | |
| --- | --- |
| Status | Approved by Manav Gupta. The version on `main` is the approved one |
| Version | 0.6, 2026-12-31. Section 9: a file that fails gets new addresses before the second try, and "Try again" is offered next to "Skip this part". 0.5: rule 1 finishes the interrupted sentence before the answer, so nothing is skipped. Rule 8 says how a waiting question keeps its place |
| Requirement prefix | PLY |
| Phase | 1 |
| Depends on | ES-02 Playlists and branches; the timings contract in ES-03 |
| Used by | ES-10 Live questions |

## 1. Purpose

The player turns a playlist into continuous audio with a synced transcript. It keeps the listener's place through seeking, questions, voice changes, refreshes and failures.

Build from the "Phase 1 build set" page of the wireframes. The "Version 2" page shows the whole product, including pilot features this spec leaves out.

### Not covered

- The playlist, positions and inserts (ES-02)
- Making audio and timings (ES-03)
- Speech recognition and real answers (ES-10). Phase 1 uses canned answers, and the talk button only pauses
- Library, studio and insights screens
- Transcript search, saved podcasts and downloads (phase 4)
- Offline listening and native apps

## 2. Requirements

| ID | Requirement |
| --- | --- |
| PLY-001 | Play, pause, seek, speed, chapter jump and asking work by keyboard and with a screen reader. |
| PLY-002 | The highlighted word is within 150 ms of the spoken word in 95% of samples, at 0.75x, 1x, 1.5x and 2x. |
| PLY-003 | Selecting a transcript word starts playback at that word. |
| PLY-004 | The original length and the time added by questions are shown separately. |
| PLY-005 | Loaded audio keeps playing when any question or event service is down. |
| PLY-006 | After a refresh or crash, the player offers to resume at the last saved word, at most 10 seconds behind where the listener was. |
| PLY-007 | Playback moves from one segment to the next without a gap, click or change in loudness that listeners notice. |
| PLY-008 | Sending a typed question lets the current sentence finish, then pauses the script. Typing alone changes nothing. |
| PLY-009 | Pressing talk pauses audio within 200 ms in 95% of tries. |
| PLY-010 | Cancelling resumes the script. After a spoken question it resumes at the start of the interrupted sentence. |
| PLY-011 | The listener can seek and play while an answer is being prepared. |
| PLY-012 | A late answer is offered, never played without being asked for. After it plays, the listener returns to where they were. |
| PLY-013 | The timeline shows the current chapter at a readable scale, the whole episode, and each question as a marked and labelled range. |
| PLY-014 | Play controls and the question box stay reachable while the transcript scrolls, on desktop and phone. |
| PLY-015 | The transcript follows the audio until the listener scrolls. Then it stops, and "Back to current word" returns. |
| PLY-016 | The listener can hear the original and return to their own copy without losing their place. |
| PLY-017 | Every live answer shows "Checked against sources by AI. Not expert-reviewed." In phase 1, canned answers show "Example answer". |
| PLY-018 | Playback continues in a background tab, and on a locked phone where the browser allows it. Known limits are written down. |
| PLY-019 | Selecting a citation shows the source passage without stopping the audio. |
| PLY-020 | The player, episode list and first spoken line say that the episode is AI-generated. |
| PLY-021 | When a newer version is published, the listener keeps their copy and is offered the new one. The offer says that questions do not move across. |
| PLY-022 | A host says the listener's question aloud before the answer, live and on replay. |

## 3. How audio plays

### 3.1 Parts

| Part | Job |
| --- | --- |
| Playlist store | Holds the current playlist version and applies events (ES-02) |
| Timeline | Turns positions into times and back, for the chosen voices |
| Scheduler | Loads, starts and joins audio |
| Session | The state in section 4; the only part that decides what plays next |
| View | Screens; holds no playback logic |

The timeline and session are plain functions with no browser calls, so most rules can be tested without audio.

### 3.2 Joining segments

The first proof run chose method A with one audio file for each chapter (decision D23). The scheduler hides the choice, so nothing else depends on it.

| Method | For | Against |
| --- | --- | --- |
| A. Two audio elements in turn | Natural pitch at every speed; simple | Start delay varies. Stopping partway through a file relies on timers, which browsers slow down in background tabs |
| B. Web Audio clock | Exact joins and stops | Changing speed changes pitch unless extra processing is added; phone lock behaviour must be tested |
| C. One stream built by the server | Exact joins; works well in the background | An insert must rebuild the stream ahead of the listener |

**One file for each chapter.** Each chapter's script is one file in the chosen voices. The player leaves it only to play an answer, then returns to the same place. Playlist items still point to segments, and each segment has a start time inside the chapter file. ES-02 needs no change. Until a chapter file is ready, for example after a voice change, the player uses segment files. It moves to the chapter file at the next segment.

**Why not one file for each sentence.** On an iPhone that added about half a second at every join, compared with about 10 ms in Chromium on a computer.

**Still a risk.** This method passed in Chromium, but no iPhone result has been recorded for it. Test it on a locked iPhone first (M5.5). If it fails, move to method C before B, because C also helps on locked phones.

### 3.3 Loading

- Keep at least 30 seconds of audio ready ahead of the listener, at the current speed.
- When playback catches up with audio still being made, show "Waiting for the next part" and continue without another tap.
- When an audio address expires, reload the playlist once and continue.

### 3.4 Highlight

Read the audio clock on every animation frame and look up the word in the render's timings. Do not use the `timeupdate` event, which fires too rarely. When the tab is hidden, stop highlighting; correct it when the tab returns.

### 3.5 Time

- Item length is the time from the start of its first sentence to the start of the next sentence, or the end of the file.
- Original length is the sum of script items. Added length is the sum of all other items.
- Show `17:34 (17:00 + 0:34)`. With no questions, show `17:00`.
- Times are recalculated after every insert, removal and voice change. The position is not.

## 4. Player states

```mermaid
stateDiagram-v2
  [*] --> Loading
  Loading --> Ready
  Loading --> Error
  Ready --> Playing: play
  Playing --> Paused: pause
  Paused --> Playing: play
  Playing --> Waiting: audio not ready
  Waiting --> Playing: audio ready
  Playing --> Capturing: talk pressed
  Paused --> Capturing: talk pressed
  Playing --> Finishing: typed question sent
  Finishing --> Asking: sentence ends
  Capturing --> Asking: question sent
  Capturing --> Playing: cancel
  Asking --> Playing: answer, not covered, cancel or 8 seconds
  Playing --> Ended
  Ended --> Playing: replay or seek
  Error --> Loading: try again
```

| State | Audio | On screen |
| --- | --- | --- |
| Loading | None | Title and last position |
| Ready, Paused | Stopped | Play button |
| Playing | Script or answer | Highlighted word |
| Waiting | Stopped | "Waiting for the next part" |
| Capturing | Stopped | Recording time, stop and cancel |
| Finishing | Current sentence | The question, "after this sentence" |
| Confirming (phase 3) | Stopped | "Is this what you asked?", with editable text |
| Asking | A host says there is a question and reads it out, then silence | The question, progress, cancel |
| Ended | None | Replay, ask, questions asked |
| Error | None | Plain reason and "Try again" |

**Rules**

1. If the listener asks while paused, playback starts when the answer is ready: the rest of the sentence, the answer, and then it pauses again. Without the rest of the sentence, those words would never be heard.
2. Playing or seeking in Asking moves to Playing. The question continues in the background and becomes a late answer (PLY-011). Pausing in Asking does the same, and the podcast stays paused.
3. After 8 seconds in Asking, play the bridge "I will add that when it is ready" and resume.
4. Not covered: play the spoken reply, show the reason, then resume. Nothing is added to the playlist.
5. Text only: show the checked text, then resume.
6. A late answer appears as a notice with "Play it" and "Later". "Play it" plays the answer without its bridge, then returns to the saved position.
7. A question asked during an answer is a follow-up. The rest of the answer plays while the follow-up is prepared.
8. Only one question is prepared at a time. A second waits, and its notice says so. It keeps the place where it was asked. Its answer plays when playback reaches it, or is offered if playback has passed it.
9. A spoken question appears as text only after the listener stops talking. Nothing is shown word by word (decision D16).
10. Confirming appears only when recognition is unsure. ES-10 sets the threshold. The question is not sent until the listener accepts the text.
11. "Edit question" cancels the pending question and puts its text back in the box. Sending it again uses a new request ID.
12. The listener's question is shown exactly as they typed it, or as it was recognised. A host also says it aloud before the answer (PLY-022), so the answer does not repeat it. The listener's own recording is never played.
13. The host may paraphrase a long or rambling question, but keeps its meaning. There is no word limit. The host's version may correct typing, leave out personal details such as names and account numbers, and replace offensive words. If that version cannot be made or spoken, play only the opening line. The question stays on screen.

## 5. Voice changes

The current segment finishes in the old voice. From the next item on, use the new voice if it is ready, otherwise the old one. Never change voice inside a sentence.

If the listener is paused, resume at the same word in the new voice if it is ready.

## 6. Original and personal copy

"Hear the original" shows only script items, joined as in the master. The saved branch does not change, and the position carries over. If the listener is inside an answer, move to the next script sentence. Asking a question returns to the personal copy.

## 7. Saving the position

Save every 10 seconds while playing, and on pause, seek, question, tab hidden and page close. Use a request that survives the page closing.

`PUT /branches/{id}/progress`

```json
{
  "position": { "segment_version_id": "...", "sentence_id": "s2", "word": 3 },
  "percent": 12,
  "device_id": "..."
}
```

```sql
create table listening_progress (
  branch_id           uuid not null references branch(id),
  device_id           uuid not null,
  segment_version_id  uuid not null references segment_version(id),
  sentence_id         text not null,
  word                int  not null,
  percent             int  not null,      -- 0 to 100
  saved_at            timestamptz not null default now(),
  primary key (branch_id, device_id)
);
```

Each device keeps its own row.

- A device that has a row resumes at its own place. If another device saved after it, and within the last hour, offer "Continue from the other device" and do not jump.
- A device with no row starts at the latest save from any device.

Saving progress does not change the branch version.

If a saved sentence is gone because its answer was removed, resume at the script sentence that followed it.

## 8. Accessibility

Target: WCAG 2.2 level AA. This is a goal until tested.

| Area | Rule |
| --- | --- |
| Keys, when the player has focus | Space: play or pause. Left and Right: 15 seconds. Up and Down: speed. No shortcut acts while typing |
| Timeline | A slider that reads "0 minutes 30 seconds of 17 minutes, chapter 1, Write the spec" |
| Question ranges | Buttons reading "Your question at 0 minutes 32 seconds, What counts as a standard change?" |
| Transcript | Paragraphs, with one tab stop for each line. Within a line, arrow keys move by word and Enter plays |
| Announcements | Question state changes are announced politely. Words are not announced as they play |
| Talk | Hold, or tap to start and tap to stop. Typing always does the same job |
| Colour | Never the only signal. Text contrast at least 4.5:1 |
| Motion | With reduced motion, the transcript jumps without sliding |
| Touch | Targets at least 44 by 44 pixels |

## 9. Failures

| What goes wrong | Player response |
| --- | --- |
| Event stream drops | Keep playing; reconnect with growing delays; reload if a version was missed |
| Audio file fails to load | Reload the playlist and try once more. If it fails again at the same place, pause with "This part could not load", "Try again" and "Skip this part" |
| Timings are missing | Play audio, highlight the whole line, report it |
| Question service is down | Keep playing; keep the typed text; say it could not be sent |
| Access removed | Finish the loaded segment, stop, and explain |
| Browser blocks autoplay | Show Play; never appear to be playing in silence |
| Microphone refused | Keep playing; explain once; focus the text box |

## 10. Tests

"Four browsers" means current Chrome, Edge, Safari and Firefox. Phones means Safari on iOS and Chrome on Android.

| Test | Covers | Method |
| --- | --- | --- |
| T-PLY-01 | 001, 014 | Complete play, seek, ask, cancel and remove by keyboard only, then with VoiceOver and NVDA |
| T-PLY-02 | 002 | Audio with a tone at each word start; compare tone and highlight times over 500 words at four speeds |
| T-PLY-03 | 003 | Select 50 random words, including inside answers and split segments |
| T-PLY-04 | 004 | Property test: totals equal the sums in 3.5 after random changes |
| T-PLY-05 | 005 | Stop the question and event services during playback; audio continues to the end of the loaded playlist |
| T-PLY-06 | 006 | Refresh and force-close at 20 random moments, including during an insert |
| T-PLY-07 | 007 | Ten listeners compare joined and single-file audio; they do no better than chance |
| T-PLY-08 | 008, 010 | Table of typed and spoken questions at sentence start, middle and end; check audio heard and resume point |
| T-PLY-09 | 009 | Measure from press to silence, 100 tries on each browser |
| T-PLY-10 | 011, 012 | Ask, seek away, wait; notice appears, plays on request, returns to the saved word |
| T-PLY-11 | 013 | Questions at 0:32, 0:33 and in chapter 3 are each visible, labelled and selectable, at 1280 and 390 pixels wide |
| T-PLY-12 | 015 | Scroll during playback; following stops and returns on request |
| T-PLY-13 | 016 | Switch between original and copy at 20 positions, including inside an answer |
| T-PLY-14 | 017 | Every inserted answer shows its label, on screen and to a screen reader |
| T-PLY-15 | 018 | Hidden tab and locked phone for 10 minutes, across at least one split segment |
| T-PLY-16 | 019 | Open a citation while playing; audio continues |
| T-PLY-18 | 020 | Check the label on the list, the player and in the first line of audio |
| T-PLY-19 | 021 | Publish version 2 while a listener has a copy with two questions; the copy is unchanged and the offer appears once |
| T-PLY-20 | 022 | Ask a short, a long and a misspelled question, and one with a name in it; a host says each aloud once, before the answer and again on replay, and the screen shows the original text |
| T-PLY-17 | Gate | Five developers ask a question and return to the episode without help |

## 11. Open points

| Point | Default until decided |
| --- | --- |
| Joining method | A, with one file for each chapter (D23). Confirm on a locked iPhone in M5.5 |
| Speeds offered | 0.75x, 1x, 1.25x, 1.5x, 2x |
| Oldest browsers supported | Current and previous major version |
| Whether 8 seconds is the right wait | Keep 8; review after the phase 3 load test |
