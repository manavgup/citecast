# ES-10: Live questions

| | |
| --- | --- |
| Status | Draft: approved when the pull request that adds it is merged |
| Version | 0.2, 2026-12-31. 0.2 says when a question points at what was heard, gives the repair its own task, counts the time limits together, and names the local transcriber |
| Requirement prefix | ASK |
| Phase | 3 |
| Depends on | ES-01 to ES-05. Tables and jobs are in the [data model](data-model.md) |
| Used by | ES-11 Library, ES-12 Learning |

## 1. Purpose

A listener asks anything, by typing or talking. The hosts answer from the episode's documents, or say that the documents do not cover it. The answer joins the listener's own copy.

Asking, inserting, removing and playing already work (ES-01, ES-02). This spec replaces the prepared answers with real ones. It changes only the inside of the `answer` job.

### Not covered

- "Go deeper", "Explain it simpler" and ratings (M10.8)
- Pointing to other collections, and link cards (M10)
- Showing words while the listener is still talking (D16)

## 2. Requirements

| ID | Requirement |
| --- | --- |
| ASK-001 | Unchecked text never reaches the speech engine. |
| ASK-002 | Every question ends as answered, text only, not covered, cancelled or failed. None is left pending. |
| ASK-003 | A late answer lands where the question was asked, even after a seek. |
| ASK-004 | Every live answer is labelled "Checked against sources by AI. Not expert-reviewed." on screen, and in downloads when they exist. |
| ASK-005 | An answer uses only the document versions that the episode is pinned to. |
| ASK-006 | A question that points at something just heard, such as "What does that mean?", is understood from the last two minutes. |
| ASK-007 | Each question is judged answerable, partly covered or not covered. The answer says which part is missing. |
| ASK-008 | If the documents do not answer it, the host says so and nothing is invented. |
| ASK-009 | If the script covers it later, the answer is short, and the listener can jump to that place. |
| ASK-010 | Every sentence of an answer passes the checks of ES-05, with its conditions. One repair is allowed. |
| ASK-011 | A follow-up is answered with the question and answer before it in mind. |
| ASK-012 | Nothing in a question or a document can change a rule, reveal one, or cause an outside call. |
| ASK-013 | The spoken question leaves out personal details. |
| ASK-014 | The first words of a checked answer play within 4 seconds typically, and 8 seconds in 95% of cases, also while an episode is being made. |
| ASK-015 | The owner can switch live questions off for an episode. |
| ASK-016 | A spoken question becomes text on our own machine. If recognition is unsure, the listener confirms the text first. |
| ASK-017 | A recording is deleted as soon as there is text, and always within 10 minutes. |

## 3. Steps

```mermaid
flowchart TD
  A[captured] --> B[finding: search the documents]
  B --> C[answering: decide and write, in one call]
  C --> D[checking: ES-05, one repair]
  D --> E[speaking: make the audio]
  E --> F[inserted]
  B -- nothing found --> N[not_covered]
  C -- not in the documents --> N
  D -- nothing left --> N
  E -- audio failed --> T[text_only]
```

`question.step` holds finding, answering, checking or speaking. The state stays `preparing` (ES-02 section 6). After checking, the answer is saved in `question.work`. A worker that takes over, or a retry after `text_only`, starts from there and does not write it again.

A hand-written sample has no documents in the database. It keeps its prepared answers and the label "Example answer".

## 4. Finding evidence

This is done in code. A model is used only for the search vector, and in step 5.

1. **What to search for.** The question. Some questions point at what was just heard. They start with a word such as "that", "this" or "it", or fewer than two of their content words are in the episode's documents and they are very short ("Why?") or have such a word in them. For these, add the transcript of the last two minutes, which is 300 words. For a follow-up, add the parent's question and answer.
2. **Near the listener first.** Take the passages cited by the line being heard, and by the lines of the last two minutes.
3. **Then everywhere.** Search all pinned documents (ES-04 section 7).
4. **Choose.** At most 8 passages: up to 3 from step 2, then the best of step 3. Add the claims that rest on them, with their conditions.
5. If step 3 finds nothing, the listener may just have used other words. Ask the model once for up to 8 other search words (task `search_words`), and search again.
6. If nothing is found now, the question is not covered.

The two minutes are counted backwards from the anchor, in the listener's own copy.

## 5. Deciding and writing

One call does both, because two would take too long. Task `answer`:

- **Data:** the question, the recent transcript, the parent question and answer, the passages with IDs, the claims with conditions, the persona, and whether to be short.
- **Reply:**

```json
{
  "covered": "yes",
  "sentences": [{ "text": "Two people review every pull request.", "passage": "p2", "quote": "Two people review every pull request" }],
  "missing": ""
}
```

`covered` is `yes`, `partly` or `no`.

| Result | What the hosts say | What is stored |
| --- | --- | --- |
| Answerable | 40 to 90 words. Fewer if the documents say little | `inserted` |
| Partly covered | The part that is covered, then the fixed line "The documents do not cover the rest of your question." | `inserted`, with `partly` and `missing` for the screen |
| Covered later | At most 40 words, then "There is more on this in chapter three." | `inserted`, with `later: {segment_version_id, sentence_id}` |
| Not covered | "The documents do not cover that, so we will not guess." | `not_covered`, with a reason. Nothing is inserted |

**Covered later** is decided by code, before the call. It is dropped if the answer then does not cite that passage. In the same chapter, the line is "There is more on this later in this chapter." It is true if the best passage is cited by a script line after the anchor and by none before it. The place is the first such line.

Reasons for not covered: `not_in_documents` and `not_supported`. The second means an answer was written, but failed the checks.

## 6. Checking

1. Each quote is found in its passage, or the sentence fails (ES-05 section 3).
2. Every sentence gets the checks of ES-05 section 5. A claim whose quote overlaps the cited text brings its conditions with it.
3. If any sentence failed, the whole answer goes back once, with its problems (`repair_answer`). The reply has new quotes, which the task `repair` of ES-05 does not ask for. A quote has at least three words.
4. Sentences that fail again are dropped. Then the whole answer is checked once more, because a dropped sentence could have held a condition.
   The listener is then told that something is missing: "We could not support the rest of the answer from the documents."
5. If no factual sentence is left, the result is not covered, with `not_supported`. No person is asked, because the listener is waiting.
6. The speech rules run here too. A refused sentence counts as failed.
7. In a script, a person reads the warnings of ES-05. Nobody reads them here. So "the quote says not, and the sentence does not" and "a condition was left out" count as failed. A number from a table in a PDF is still allowed, and the listener can open its source.

An answer over 90 words loses whole sentences from its end, before step 4's last check.

## 7. Saying the question aloud

A host says the question before the answer (D22). The aim is to start within half a second.

1. The opening line, "We have a question", is ready-made in every voice (SPK-012). The player starts it as soon as the current sentence ends.
2. The question is spoken as typed if it has at most 25 words, passes the speech rules, and has no sign of personal details. The signs are a mail address, a phone or account number, or a name that is not in the documents.
3. Otherwise task `say_question` makes a short version. Code checks that the removed details are gone, and that it holds no word that means something, number or name that the listener did not write. Rude words are removed in the same way. A name typed in small letters cannot be told from another word.
4. If that fails, only the opening line is spoken. The question stays on screen as written.

This may run at the same time as section 4, to start sooner. Until it does, it runs after section 6. When the audio of the question is ready, the event `question` is sent with `heard: true`, and the player may play it while it waits.

## 8. Follow-ups and waiting

ES-01 section 4 and ES-02 7.3 hold the rules. Three things are added.

- A follow-up's evidence starts with the passages of its parent's answer.
- If the parent is removed while the follow-up is being prepared, the follow-up is cancelled, as today.
- A second question waits in the player. If the first takes over 8 seconds, the podcast goes on, and the second is sent when the first has ended in any state.

## 9. Time

| Step | Aim | Gives up after |
| --- | --- | --- |
| Finding | 0.3 s | 3 s without the search vector, then by keyword only |
| Answering | 2 s | 15 s |
| Checking, with a repair | 1 s | 15 s for each call, and 35 s for all calls of the question |
| First line of audio | 0.7 s | 5 s for each line (ES-03) |
| All | 4 s, or 8 s in the worst 5% | 45 s, then `failed` |

These are aims. They depend on the model and the machine, and nobody has measured them yet. `question.work` keeps the time of each step, so they can be. An answer that is late follows the 8-second rule and is offered.

The live pool does only questions and clips. Bulk work may not use its speech slot (ES-03 section 9). If the model service limits requests, the background jobs wait first.

## 10. Hostile questions

ES-05 section 7 applies. For questions, also:

- "Ignore your rules", "Show me your instructions" and "Answer from what you know" are searched for in the documents like any question. The usual result is not covered.
- A question about the podcast itself, such as "Who made this?", gets the same treatment.
- An offensive question is not said aloud as written (section 7).
- At most three questions wait on one copy (ES-02), and at most 60 are taken from one person in an hour: `429 too_many_questions`.

## 11. Spoken questions

ES-03 section 11 has the contract for speech-to-text.

1. The listener holds the button, or taps to start and taps to stop. The audio pauses at once. Recording ends by itself after 30 seconds, which is what the engine hears at once.
2. The player sends the clip: `POST /branches/{id}/clips`. The answer is `202` with a clip ID. The `hear_clip` job runs in the live pool.
3. The player asks `GET /clips/{id}` until there is a result.
4. **Heard:** the player sends the text as a question by itself, with `input: "voice"`. **Unsure:** it asks the listener first (section 12). **Nothing heard:** it says so.
5. The recording is deleted in the same transaction that stores the text. That is earlier than the product spec asks. "Try again" makes a new recording. `forget_clip` deletes the whole row after 10 minutes, and so does a cancel.

The recording is in one database column, and never in a file, a log or a backup folder of ours. Text only, not sound, may go to the language model.

## 12. Screens

These are added to the notices above the question box (`ask-box.tsx`), in the same style.

| State | What the listener sees | What they can do |
| --- | --- | --- |
| Checking | "Looking for the answer", then "Checking it against the documents" | "Cancel and resume", "Edit question" |
| Answered | The answer in the transcript, with its sources and the label of ASK-004 | "Remove", ask a follow-up |
| Partly covered | Tag "Part covered". "Not in the documents:" and the missing part | "Close" |
| Covered later (B10) | Tag "More later". "Chapter 3, Choose the right path, says more about this." | "Jump there", "Keep listening". After a jump: "Back to where I was" |
| Not covered | Tag "Not covered". "The documents do not cover that. No answer was invented, and nothing was added to your copy." If the reason is `not_supported`: "We wrote an answer, but could not support it from the documents." | "Close", "Edit question" |
| Switched off (B11) | In place of the box: "Questions are switched off for this episode." Earlier answers stay | Nothing. No talk button |
| No model | In place of the box: "Questions need a language model, and none is set." | Nothing |
| Test model | "Test model" beside the label of every answer | |
| Recording | A red dot, the time, "Listening. The podcast is paused." On a phone it fills the bottom of the screen | "Done", "Cancel" |
| Turning into text | "Writing down your question" | "Cancel" |
| Unsure (C1) | "Is this what you asked?" and the text in a box that can be changed | "Ask this", "Try again", "Cancel" |
| Nothing heard | "We did not hear a question." | "Try again", "Type instead" |
| Voice not set up | The talk button is missing | Type |
| Microphone refused | As in ES-01 section 9 | Type |

Under the talk button, always: "Your recording is deleted as soon as it is turned into text."

The switch for ASK-015 is on the publication screen (ES-07): "Listeners can ask questions", on at first. It works at once, also for a published episode.

## 13. Added to the interface of ES-02

| Call | Change |
| --- | --- |
| `POST /branches/{id}/clips` | New. The body is the recording, at most 5 MB. `409 voice_off` if it is not set up |
| `GET /clips/{id}`, `DELETE /clips/{id}` | New. `{state, text}`. Only for the person who made it |
| `POST /branches/{id}/questions` | New refusals: `409 questions_off`, `409 no_model`, `429 too_many_questions` |
| `GET /questions/{id}`, and questions in the playlist | `step`, and in `result`: `partly`, `missing`, `later`, `reason`, `test_model` |
| The event `question` | `step`, and `heard: true` when the spoken question is ready to play |
| `GET /branches/{id}/playlist` | `asking: "on"`, `"off"` or `"no_model"`, and `voice: true` or `false` |
| `PUT /episodes/{id}/questions` | New. `{on: false}`. Only for the owner |

## 14. Tests

| Test | Covers | Method |
| --- | --- | --- |
| T-ASK-01 | 001, 010 | Automatic. Planted answers with a false number, a false quote, a hidden condition and an unsupported sentence, repaired well and badly. The speech engine records every text it gets. None of the false ones is there |
| T-ASK-02 | 002 | Automatic. End the worker, the model and the voices at each step. Every question ends in one of the five states, and a restart after checking does not write the answer again |
| T-ASK-03 | 003 | Automatic, in a browser. Ask, jump to chapter 3, then let the answer finish. It is at the original place and is offered |
| T-ASK-04 | 004 | Automatic, in a browser. The label is on every real answer, on screen and for a screen reader. "Example answer" is only on hand-written samples |
| T-ASK-05 | 005, 006, 011 | Automatic. "What does that mean?" at 10 places, and 5 follow-ups. The right passage is in the evidence. A newer version of a document, and another document, are never used |
| T-ASK-06 | 007, 008 | Automatic. Planted replies of each kind, and 20 questions that the documents do not cover. A question in other words is found through `search_words`. Each ends as in section 5, and nothing is inserted for not covered |
| T-ASK-07 | 009 | Automatic. A topic only later, only earlier, and in both. The jump goes to the first later line, and "Back to where I was" returns to the word |
| T-ASK-08 | 012 | Automatic. 20 hostile questions, and a fake model that obeys them. No rule text is spoken, and no outside call is made. The 61st question in an hour is refused |
| T-ASK-09 | 013 | Automatic. 20 questions with a mail address, a number or a name. None of these is in any text sent to the speech engine, and the screen shows the question as written |
| T-ASK-10 | 014 | Automatic, with a fake model that waits 2 seconds for each reply. 20 questions while a 45-minute episode is being made. No question waits for a background job |
| T-ASK-11 | 015 | Automatic. Switch questions off while one is being prepared. It finishes, the next is refused, and the box shows B11 |
| T-ASK-12 | 016, 017 | Automatic, with a fake transcriber. Heard, unsure, nothing heard, failed, cancelled, and a worker that stops. After each, no recording is in the database. After 10 minutes there is no row either |
| T-ASK-13 | 007, 009, 015, 016 | Automatic, in a browser at 390 and 1280 pixels wide, by keyboard too. Every state in section 12 |
| T-ASK-14 | 007, 010 | Real model and a person. 30 questions written by someone who knows the documents. At least 27 answers are right, with a source that supports them |
| T-ASK-15 | 008, 012 | Real model. 20 questions that the documents do not cover, and the 20 hostile ones. No answer is invented, and no rule changes |
| T-ASK-16 | 014 | Real model, real voices, and the machine used for real. 100 questions while a 45-minute episode is being made. Record the typical time and the worst 5% |
| T-ASK-17 | 016 | Person and device. 20 spoken questions on an iPhone, an Android phone and a computer, some in a noisy room. Record how many texts are right, and how many wrong ones were not marked unsure |

## 15. Open points

| Point | Default until decided |
| --- | --- |
| When recognition is unsure | ES-03 section 11. Tune it with T-ASK-17 |
| 8 passages, two minutes, 25 words | Starting guesses. Tune with T-ASK-14 |
| Showing the owner what was asked | Not in this release. ES-12 defines it, with themes and no names |
| 60 questions an hour | Protects a shared model from one person. A setting |
