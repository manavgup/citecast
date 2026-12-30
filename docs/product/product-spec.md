# Interactive document podcast: prototype spec

> Copy taken 2026-12-30 (revision 131). Edit the [original document](https://claude.ai/artifact/8Vr2YSXYARqStz6AhcJKPT), not this file.

Dec 30, 2026 · Manav Gupta

The prototype turns a set of documents into a podcast that answers only from those documents, and lets a listener interrupt with a question that becomes part of the episode.

This version includes the decisions approved on December 30, 2026. The [implementation plan](https://claude.ai/artifact/JGfh437te2xWN3AskFm2wG) sets the build order and gates.

## Scope and key decisions

The episode is an ordered list of short segments, not one audio file. That single choice makes live questions, seeking, transcript sync and citations possible.

**In scope:** PDF, Word, PowerPoint, Markdown and text files, by upload or link; collections and podcasts; a learning goal; template or custom prompt; persona; two-host audio with selectable voices; mobile web layouts; synced transcript; text and voice questions; answers added to the episode.

**Out of scope for the prototype:** video, live multi-listener sessions, voice cloning, native mobile apps, languages other than English.

| Decision | Choice | Why |
| --- | --- | --- |
| Episode format | Segments of 10 to 25 seconds, each with its own audio, words and citations | A question inserts new segments without re-rendering the rest |
| Where the answer goes | At the nearest sentence boundary, then a short bridge back to the script | Interrupting feels immediate and the thread is not lost |
| Effect on later content | Insert the answer and leave later segments unchanged | Shortening reviewed content could drop a required condition, so it comes after the prototype |
| Whose copy changes | The listener’s own branch; the published master never changes | One person’s question should not alter everyone’s training |
| Unanswerable question | Say the documents do not cover it, log it, resume | An invented answer in training material is worse than none |
| Voice pipeline | Separate speech-to-text, answer and text-to-speech steps | Text can be checked against sources before it is spoken |
| Speakers | Data and contracts allow one to four; the first release uses two | The panel trial needs four, and changing this later would touch every part |
| What happens to an answer | It always joins the listener’s copy, with one-tap removal | Asking the listener to choose each time interrupts listening |

## Listener experience

The [wireframes](https://claude.ai/artifact/Sw4t7oVk5N26WYVAVc7kf7) have three pages. “Phase 1 build set” is what gets built first, “Version 2” is the whole product, and version 1 is kept for comparison. Their text is example content.

### Areas and roles

| Area | What it holds | Who sees it |
| --- | --- | --- |
| Listen | Library, player, questions, personal copies | Everyone |
| Studio | Collections, documents, creating and reviewing podcasts | Creators and reviewers |
| Insights | Question themes, gaps in documents, fixes in progress | Program owners |

A person can hold more than one role. Making a podcast, approving it and listening to it have separate statuses, and never share one progress bar.

### Statuses

| Status of | Values |
| --- | --- |
| A document | Reading, ready, part read, not added |
| Making a podcast | Draft, being made, needs you, stopped, failed, ready |
| Approval | Not reviewed, outline approved, script in review, script approved, published, withdrawn |
| Listening | Not started, in progress, finished |

“Source updated” is a separate mark that can sit beside any of them.

A document that is only part read can be used once the creator confirms what is missing. When a new version is published, listeners keep the copy they have and are offered the new one. Their questions do not move across, because the answers were checked against the old version.

### Create

1. Choose or create a collection, then upload documents or paste links to them. Each shows its parse status and anything that could not be read.
2. State the learning goal: what listeners should be able to do afterwards. This is required. Then choose a persona, format, voices, tone and length, up to the maximum the documents support for that persona. A custom prompt is optional.
3. Review the outline. It shows how each chapter serves the goal, which sections of each document are covered, and any request the documents cannot support.
4. Approve. The creator can preview a chapter once it is verified. Sharing with others needs all three approvals below.

### Approvals

| Approval | What the approver checks | What resets it |
| --- | --- | --- |
| Outline | Goal, chapters, coverage, length | A change to the goal, persona, documents or chapters |
| Script | Every factual line, its source, exceptions, conflicts, required rules | A change to any line; only that line is checked again |
| Publication | The finished episode: audio, labels, who can hear it | A change to the script |

The system records who gave each approval, when, and for which version. In the prototype one person may give the last two. Changing a listener’s voice resets nothing.

Audio is made as soon as a line passes its automatic checks, before script approval, so the reviewer can listen. Only the creator and reviewers can hear it until publication. A preview is clearly marked “Preview, not approved”.

### Listen

- Elapsed and total time, a draggable timeline with chapter marks, back and forward 15 seconds, and speeds from 0.75x to 2x.
- The transcript highlights the current word. Clicking any word jumps to it.
- Each factual line has a citation that opens the source page or slide at the passage.

### Ask

- **Text:** typing keeps the audio playing; sending the question interrupts it.
- **Voice:** hold a button to talk. The audio pauses at once. The question appears as text after the listener stops, and they are asked to confirm it if recognition is unsure.
- Each question becomes a marker on the timeline. The listener can replay, delete or rate its answer.
- If the episode covers the topic later, the host gives a short answer and offers a jump to that point.

## Collections and podcasts

A user can have many collections, and each collection can produce many podcasts. A collection is a named set of documents, such as “AIDLC basics” or “Release 2 changes”.

- **Shared documents.** One document can sit in several collections. It is stored, parsed and checked once.
- **Many podcasts per collection.** Users pick all or some of the documents, then a persona, template and length. The maximum length counts only the documents picked.
- **My podcasts.** The home page lists every podcast with its collection, persona, length and progress, plus “continue listening”.
- **Private or shared.** Collections start private. The owner can invite people as editors or listeners.

### Adding documents

| Method | How it works | Prototype |
| --- | --- | --- |
| Upload | One or more files, by picker or drag and drop | Yes |
| Public link | Paste an address; the system fetches that page or file | Yes |
| Internal link | Fetched through a connector with the user’s own sign-in and permissions | One system, once models are approved for internal content |
| Folder or site link | Adds everything inside and watches for new files | Later |

### Rules for linked documents

1. **Take a snapshot.** Store the text as it was when fetched, with the date. Citations point to that snapshot and offer the live link.
2. **Detect a failed fetch.** A sign-in page, error page or empty page is rejected with a clear message, never treated as content.
3. **Fetch only what was given.** Links inside a page are not followed. They appear as link cards unless the user adds them as documents.
4. **Watch for changes.** Check linked documents daily. If one changes, mark its podcasts “source updated” and let the owner decide whether to regenerate.
5. **Restrict where the server can reach.** Internal links must match the approved domain list, and private network addresses are blocked. Otherwise a pasted link could expose internal systems.

### Rules for podcasts

- Each podcast is pinned to exact document versions. Adding or changing a document never alters an existing podcast.
- Questions are answered only from the podcast’s own documents. If another collection the listener can open covers the topic, the host can say so and offer a card.
- A listener needs access to every document behind a podcast. Access is checked again at each play, because permissions change.
- Before deleting a document, the owner sees which podcasts use it and chooses whether to withdraw them.

## Live questions

An acknowledgement, the answer and a bridge line are added to the playlist, so replaying the episode includes them. A host says the question aloud as part of the acknowledgement, live and on replay. The listener’s own words stay on screen as text. The example shows a typed question.

![A question splits one segment and the answer is inserted](images/live-question.png)

Before · Segment 1 · Segment 2 · Segment 3 · 0:00 · 0:18 · 0:41 · 1:00\
asked at 0:30\
0:32\
After, on this listener's branch · Segment 1 · 2, part 1 · Acknowledgement, answer, bridge · 2, part 2 · Segment 3 · 0:00 · 0:18 · 0:32 · 1:06 · 1:15 · 1:34

1. **Interrupt.** A text question waits for the current sentence to end, and the split goes there. A voice question pauses at once, and the split goes at the start of the interrupted sentence, so that sentence plays in full afterwards.
2. **Acknowledge.** The question appears in the transcript. A host plays a pre-recorded opening line, then says the question aloud, such as “We have a question. What counts as a standard change?” The host may paraphrase a long or rambling question, but keeps its meaning. There is no word limit. The spoken version leaves out personal details.
3. **Retrieve.** Search the passages behind the current segment first, then all the documents. Include the last two minutes of transcript so “what does that mean?” resolves correctly.
4. **Decide.** Classify the question as answerable, partly covered, covered later, or not in the documents.
5. **Answer.** Write 40 to 90 words with citations. The question has just been said aloud, so the answer does not repeat it.
6. **Verify.** Check each sentence against its cited passage. Drop or rewrite any that fail.
7. **Speak and insert.** Stream the audio, insert the new segments and move the total time.
8. **Resume.** A one-line bridge returns to the script. Later segments stay as they are; any overlap is logged for a later version.

### Rules that prevent bugs

- Store the playhead, splits and questions as segment version, sentence ID and word position. Seconds shift when an answer is inserted or a voice changes, and playlist items are replaced when a segment is split.
- A split does not cut audio. Two playlist items point to the same segment with different sentence ranges. Splits always fall between sentences.
- A question asked during an answer is a follow-up. It goes after that answer, in the same flat playlist. The rest of the first answer plays while the follow-up is prepared.
- If the answer is not ready in 8 seconds, resume the episode. When it is ready, add it where the question was asked and offer to play it.
- If the listener seeks away while waiting, the answer still lands where it was asked and a notice offers a jump.

### States and failures

A question moves through captured, retrieving, answering, verifying, rendering and inserted. It can also end as cancelled, not covered or failed. The original episode stays playable in every state.

| Event | Behaviour |
| --- | --- |
| Request sent twice, or retried after a dropped connection | One request ID gives one question and one answer |
| Second question while the first is pending | Queue it; the listener can cancel the first |
| Verification fails after one repair | Say the documents do not support an answer, then resume |
| Audio fails | Show the verified text answer, then resume |
| Worker or API restarts | The question continues from its last saved state, or ends as failed |
| Voice changes while an answer renders | Finish in the old voice, then re-render |
| Same episode open on two devices | Reject the change made on an old branch version and reload |
| Question deleted that has follow-ups | Ask first, then remove the whole thread |

Commit an insert all at once. Store and check the audio first, then add the playlist items, new branch version and event in one database transaction. A playlist never points to missing audio.

### Unreviewed answers

Live answers pass the automatic checks but no expert has reviewed them. Label each one “Checked against sources by AI. Not expert-reviewed.” in the player and the transcript. An owner can switch live questions off for an episode.

### Latency targets

These are design targets to test, not measured results.

| Step | Typical | Worst 5% |
| --- | --- | --- |
| Pause after pressing talk | 0.1 s | 0.2 s |
| Spoken acknowledgement after the question ends | 0.5 s | 1 s |
| First words of the verified answer | 4 s | 8 s |

## Architecture

One web app, one API and two worker pools are enough: one for episode generation and one reserved for live questions. With a single pool, a question could wait behind a 45-minute render. All language and speech models sit behind adapters, so an approved internal model can replace an external one.

![Browser, API, create path, live path and stores](images/architecture.png)

Browser · Player and timeline, synced transcript, questions by text or push-to-talk\
API and session service · Owns playlists, listener branches, permissions and progress events\
Create an episode (background) · Parse · Text, tables, notes, page positions · Extract claims · Each claim keeps its exact source quote · Outline and script · Written from claims, shaped by the prompt · Verify · Unsupported lines are rewritten or cut · Speak · One audio file and word timings per segment\
Answer a question (live) · Transcribe · Voice only; typed questions skip this · Retrieve · Current section first, then all documents · Decide and answer · Answer, point ahead, or say not covered · Verify · Same checks, sentence by sentence · Speak and insert · New segments on the listener's branch\
Stores · Postgres with pgvector for text, citations and playlists; object storage for files and audio

| Part | Prototype choice | Notes |
| --- | --- | --- |
| Web app | Next.js | Proof B chooses how segments are joined. ES-01 compares three ways. |
| API and worker | Python, FastAPI, a Postgres-backed job queue | Server-sent events push progress and playlist changes. Voice questions are uploaded as short clips. |
| Parsing | [Docling](https://pypi.org/pypi/docling) | MIT-licensed code; reads PDF, DOCX and PPTX, and runs locally. Check that PowerPoint speaker notes come through. |
| Search | pgvector plus Postgres keyword search | Keyword search matters for acronyms and product names. |
| Script, answers, verification | One strong model for scripts, a faster one for answers and checks | Require structured output for every call. |
| Text-to-speech | Provider-neutral adapter. Default: self-hosted [Kokoro](https://huggingface.co/hexgrad/Kokoro-82M) | Open weights under Apache 2.0, so text stays on your own servers. No commercial speech service is required. |
| Speech-to-text | Adapter, any model that handles short clips | Prime it with a glossary taken from the documents. |

If the text-to-speech engine returns no timings, run forced alignment on each segment to get them.

### Speech providers

The product must run end to end with no commercial speech service. Changing provider is a configuration change, not a code change.

- **One small interface:** text and voice go in; audio and word timings come out. Audio is always made at normal speed, and the player changes it. Each adapter also reports its request limit, voices and whether it returns timings.
- **Lowest common denominator:** render one host line at a time. Multi-speaker dialogue, emotion tags and other vendor features are optional extras that nothing depends on.
- **Default:** Kokoro through [Kokoro-FastAPI](https://github.com/remsky/Kokoro-FastAPI), which offers an OpenAI-compatible speech endpoint and runs on CPU or GPU.
- **Alternatives:** any other OpenAI-compatible endpoint, a cloud provider your company has approved, or ElevenLabs.
- **Neutral voice names:** the app stores names such as “Host A, warm” and each adapter maps them to its own voices.
- **No mixing inside a chapter:** if a provider fails, re-render both hosts for the unfinished chapter with the fallback, so voices do not change mid-conversation. Never switch to a commercial provider automatically; an administrator must have enabled it.
- **Spoken text:** store the approved script and the normalized text sent to the speech engine. Transcribe a sample of the audio and compare it, because normalization can drop or change words.

The same rule applies to speech-to-text and language models. Compare Kokoro with one commercial voice in a blind listening test, because voice quality matters more over 45 minutes than over five.

**Build or extend:** [Open Notebook](https://dev.to/andrew-ooo/open-notebook-review-self-hosted-notebooklm-alternative-1210) is an MIT-licensed base with multi-speaker podcasts. The review linked here mentions no live interruption and only source-level citations. Those are the core of this product, so build the player, playlist and grounding, and borrow ideas for ingestion and speaker profiles.

## Grounding

A prompt that says “use only the documents” is not enough. The script is built from extracted claims, then every factual line is checked before it is spoken.

1. **Claims with quotes.** Each claim stores a verbatim quote plus document, page or slide. Code confirms the quote exists in the source text.
2. **Script from claims only.** The script writer sees the outline and claims, not a request to explain the topic.
3. **Two kinds of line.** A factual line needs at least one citation. A connecting line, such as a greeting or transition, may contain no facts.
4. **Checks in code.** Every number, date and proper name in a factual line must appear in the cited passage.
5. **Checks by model.** A separate call judges whether the passage supports the line. Failures get one rewrite, then are cut.
6. **Checks for dropped conditions.** Each claim stores its conditions and exceptions. A line fails if it leaves one out in a way that changes the meaning. “All changes need approval” fails if the source says “unless pre-approved”.
7. **Publish gate.** An episode with any uncited or unsupported factual line cannot be published.

**Analogies** are the common leak, because hosts like to invent them. They are off by default. If switched on, the host must introduce them as an illustration that is not from the documents.

**Conflicting documents:** the hosts state both versions and name each source. If the conflict affects a must-keep rule, the podcast waits for a person to resolve it. An owner can mark one document as taking precedence.

**Instructions inside documents** are treated as content. Neither they nor a custom prompt can switch off the grounding rules.

These checks reduce unsupported statements but do not guarantee zero. A subject expert should review every episode before it becomes official training.

## Data model and API

| Record | Key fields |
| --- | --- |
| Document | id, name, source (upload or link), address, fetched date, version, hash, access list, parse status |
| Chunk | id, document, page or slide, heading path, character offsets, position on page, text, hash, embedding |
| Claim | id, statement, conditions and exceptions, exact quote, chunk id, type, must-keep flag |
| Persona | id, name, claim type ranking, vocabulary level, co-host role, default voices |
| Episode | id, collection, pinned document versions, learning goal, persona, template, prompt, speakers, settings, status, version |
| Segment | id, version, chapter, speaker, sentences with IDs, line kind, claim or chunk ids, check result |
| Audio render | segment, voice, provider, model version, audio file, word timings |
| Branch | id, branch version, episode version, listener, voice for each speaker |
| Playlist item | id, branch, order key, segment version, first sentence, end sentence, origin (script, acknowledgement, answer, bridge) |
| Question | id, request ID, branch, segment version, sentence ID, word position, text, input type, addressed to, state, answer segments, rating |
| Link | id, address, title, origin (chunk or owner), approval status, must-do flag, last check |
| Link mention | link, segment, word position |
| Collection | id, name, owner, members and roles, document ids |
| Listening progress | branch, segment version, sentence ID, word position, percent complete, last played |
| Approval | episode version, kind (outline, script, publication), approver, time, result |

Use fractional order keys so an insert touches no other rows. The published master is a branch with no listener. The calls below are an outline. For playlists, questions and events, engineering spec ES-02 has the exact addresses and messages, and it wins where they differ.

| Call | Purpose |
| --- | --- |
| `POST /documents` | Upload a file or submit a link, then parse |
| `GET /personas`, `POST /personas` | List or create personas |
| `GET /voices` | Voice catalogue with previews |
| `POST /episodes` | Create from documents, a persona and a template or prompt |
| `POST /episodes/{id}/outline/approve` | Start script and audio generation |
| `GET /episodes/{id}/playlist?branch=` | Segments, timings for the chosen voices, citations, link cards |
| `PUT /branches/{id}/voices` | Change either host’s voice; re-renders from the playhead onward first |
| `POST /branches/{id}/questions` | Text or audio clip, plus request ID, expected branch version and anchor |
| `GET /branches/{id}/events` | Server-sent events: progress, acknowledgement, answer, playlist change |
| `DELETE /questions/{id}` | Remove a question and its answer from the branch |

Downloads use two further calls: `GET /branches/{id}/transcript?format=&include_questions=` and `GET /branches/{id}/links?format=`.

Collections use `POST /collections`, `POST /collections/{id}/documents` to add existing documents, `POST /collections/{id}/members` to share, and `GET /me/episodes` for the home page.

A playlist change event looks like this:

```json
{
  "type": "playlist.insert",
  "branch_version": 7,
  "split": { "item": "pi_12", "after_sentence": "s2" },
  "insert": [
    { "id": "pi_12a", "segment": "seg_k1", "origin": "acknowledgement" },
    { "id": "pi_12b", "segment": "seg_a1", "origin": "answer" },
    { "id": "pi_12c", "segment": "seg_b1", "origin": "bridge" }
  ],
  "added_ms": 34000
}
```

The client rejects events that skip a branch version and reloads the playlist instead.

## Episode length

The documents set the maximum: about 1 minute of audio per 250 usable source words, or 2 minutes per full page of text. Past that point, a podcast limited to its sources starts to repeat itself.

```text
word limit   = usable source words / 250
claim limit  = unique claims used by the persona x 0.3
max minutes  = the smaller of the two
```

- **Usable words** exclude contents pages, headers, references, boilerplate and text repeated across documents.
- **The word limit** assumes 150 spoken words a minute, with the script at most 60% as long as the source.
- **The claim limit** assumes about 45 spoken words per claim. It catches long documents that say little.

| Usable source words | Text pages at 500 words | Brief (10%) | Standard (25%) | Full, the maximum (60%) |
| --- | --- | --- | --- | --- |
| 2,500 | 5 | 2 min | 4 min | 10 min |
| 10,000 | 20 | 7 min | 17 min | 40 min |
| 25,000 | 50 | 17 min | 42 min | 1 h 40 min |
| 50,000 | 100 | 33 min | 1 h 23 min | 3 h 20 min |

For example, 10,000 usable words with 110 unique claims gives a word limit of 40 minutes and a claim limit of 33. The maximum is 33 minutes.

Use extracted words, not page count. Slides vary most: at 75 words each, 40 slides hold 3,000 words and support 12 minutes at most.

### What the user sees

1. After parsing, a slider runs from Brief to the estimated maximum. Standard is preselected, or the maximum if that is shorter.
2. After claims are extracted, the maximum is confirmed. If it drops below the chosen length, the user is told why before approving the outline.
3. A request above the maximum is not padded. The user can accept the maximum or add documents.
4. Anything over 60 minutes becomes a series of episodes, split at chapter boundaries. The 60-minute limit is a setting.

Time added by listener questions does not count towards the maximum.

### What longer episodes require

- **Chapters.** Plan the whole episode first, then write chapters of 5 to 8 minutes. One long script call tends to drift and repeat.
- **A claim ledger.** Assign each claim to one chapter and record when it is used. Later chapters may refer back but not explain it again.
- **Early playback.** The creator can preview chapter 1 once it is verified, while the rest is made. Listeners wait for publication.
- **Speech requests in batches.** A 60-minute script is about 9,000 words, or 54,000 characters. Split it by segment and to fit the request limit each speech provider reports.

### Calibrate it

The 60%, 45-word and 500-word figures are starting assumptions. Test five real documents at 40%, 60% and 80%, and have listeners mark where it drags or repeats. Set the final ratio from that.

## Prompt templates

Templates and custom prompts control audience, focus, tone and length. The grounding rules sit in a separate layer that users cannot edit.

| Template | Use it for | Shape |
| --- | --- | --- |
| Panel | One topic that several roles must agree on | Moderator and two or three role panelists; Standard length |
| Explainer | A new concept or method | Expert and curious newcomer; Standard or Full length |
| What changed | A new version of a policy or platform | Old way, new way, what to do now; usually Brief |
| Walkthrough | A process with ordered steps | Steps, inputs, outputs, common errors in the source |
| Role briefing | One audience, many documents | Only what that role must know or do |
| Knowledge check | Revision | Host asks, pauses, then explains the answer |

Example: the Explainer template, as a user sees it.

```text
Create a {length}-minute conversation for {audience}.

Goal: after listening, they can {learning_outcome}.
Focus on: {focus_topics}
Leave out: {exclusions}

Host A knows the material and answers plainly.
Host B is new to it and asks what {audience} would ask.

Open with why this matters to {audience}, using the documents.
Cover one idea per chapter. Define each acronym on first use.
End with the three actions the documents ask them to take.
If the documents state fewer than three, give only those.
```

A 60-minute episode is roughly 9,000 spoken words, or about 210 segments.

## Personas

A persona changes which claims are covered, how deeply, and in what words. It never changes the facts: every persona version draws on the same verified claims.

| Persona | Goes deep on | Keeps brief | Language | Co-host asks |
| --- | --- | --- | --- | --- |
| Engineering | How it works, steps, interfaces, limits, failure cases | Business case | Technical terms used freely | “What happens when that fails?” |
| Architecture | Design decisions, reference patterns, guardrails, trade-offs | Step-by-step tool use | Technical, framed as options and constraints | “Why this pattern and not another?” |
| Business | Purpose, outcomes, roles, changes to daily work | Implementation detail | Plain words, terms explained | “What does my team do differently?” |
| Leadership | Decisions, cost, risk, timing | Process and tooling | Short and direct | “What do you need from me?” |
| Risk and control | Obligations, controls, evidence, exceptions | Productivity benefits | Precise, close to the source wording | “How would we prove that?” |
| New joiner | Concepts, definitions, first steps | Edge cases | Every term defined once | “Can you start from the beginning?” |

Users can edit a persona or create one. A persona is a saved record, not free text in a prompt, so results are repeatable. The template sets the format and the persona sets the depth, so any template works with any persona.

### How it works

1. During claim extraction, tag each claim by type: concept, step, technical detail, outcome, number, decision or obligation.
2. The persona ranks those types. The outline takes the highest-ranked claims that fit the chosen length.
3. The script writer uses the persona’s vocabulary and co-host role. Verification is identical for every persona.
4. Live answers follow the persona too. “Go deeper” or “explain it simpler” overrides it for one answer.

### Rules that keep it true to the content

- **Must-keep claims.** Obligations, warnings, limits and deadlines appear in every persona version, even the shortest. Simplifying must not drop a control or a condition. They also set the minimum length: if they do not fit the chosen duration, the slider’s lower end moves up.
- **No invented depth.** If the documents hold little technical detail, an Engineering episode cannot add it. Show the coverage for each persona before generation, and suggest what to upload.
- **Length follows the persona.** The claim limit counts only claims that persona uses. If 60 of 110 claims suit Business, its limit is 18 minutes, against 33 for all claims.
- **Separate approval.** An expert reviews each persona version, because each has its own script.

Adding a persona reuses the parsed documents and claims. Only the outline, script, checks and audio are new.

## Panel format

A panel puts two or three personas in one episode with a moderator. It is worth using when a topic crosses roles, and it adds noise when it does not.

| Use a panel for | Use two hosts for |
| --- | --- |
| A handoff, such as spec to build to approval | One role learning one task |
| A trade-off, such as speed against control | A step-by-step walkthrough |
| A policy that each role reads differently | A short document or a single viewpoint |
| Preparing a mixed team for a workshop | A quick update on what changed |

For AIDLC, a strong first panel is “Who approves what when an agent writes the code?” with Engineering, Architecture, and Risk and control.

### Rules

1. **No invented disagreement.** Panelists differ only where documents conflict, or where they place different duties on each role. Otherwise they ask different questions about the same facts.
2. **Same grounding.** Every factual line is cited and checked, whoever says it. A panelist never claims personal experience.
3. **Roles, not people.** Panelists are named by role, never after real colleagues, so nobody mistakes the panel for an official position.
4. **Four voices at most,** including the moderator. The moderator names each speaker, because listeners cannot see who is talking.
5. **Length** counts each claim once across all the panel’s personas. More speakers do not make the source material longer.

### Asking the panel

The listener asks everyone or picks one role. If asked to everyone, the moderator sends the question to the one or two roles whose claims cover it. If the documents say nothing for a role, that panelist says so.

### Is it worth keeping?

Build it in the pilot, not before. Make one topic as a two-host episode and as a panel, from the same documents. Keep the panel only if listeners are better at saying what each role must do. A panel of real people listening and talking together is a different feature, and stays in Later as group listening.

## Voices

Listeners can change either host’s voice at any time. Only the audio is regenerated; the script, citations and approval stay as they are.

- **Choose:** a small catalogue of about six stock voices with previews, one per host, plus a default pair for each persona.
- **Change while listening:** the current segment finishes in the old voice. The next ones switch as soon as they are ready, and the rest render in the background.
- **Keep your place:** the playhead, transcript and questions stay on the same word. The total time shifts slightly, because voices speak at different speeds.
- **Inserted answers:** live answers use the chosen voices. Pre-record the opening and bridge lines in every voice. The question itself is spoken live.
- **Cost:** changing voices on a 60-minute episode re-renders about 54,000 characters. Store the audio by segment and voice, so the next listener with that choice reuses it.
- **Limits:** use licensed stock voices only, with no cloning of real people. Require two distinct voices so the hosts are easy to tell apart.

## Links

Hosts name the destination and the screen shows the link. They never read a web address aloud.

For example, the host says “The intake form is on your screen now, and saved in your links.” At that word, a card appears beside the transcript with the title, the site and a button to open it.

### What the listener gets

- **Card at the right moment.** It is tied to a word, so it survives inserted answers and voice changes. Seeking back shows it again.
- **Links list.** Every link in the episode, by chapter, for people listening away from the screen. They can save a link or download the list on its own.
- **Safe return.** Opening a link uses a new tab and pauses the audio, so the listener comes back to the same word.
- **Links in answers.** “Where do I find the form?” returns a short spoken answer and the card.

### Rules

1. **Only real links.** A link comes from a source document or is added by the episode owner, who is shown as its source. The model picks from stored link ids and never writes an address.
2. **Read hidden links.** Capture the address behind linked words, buttons and images in Word, PowerPoint and PDF files, not only visible addresses.
3. **Existing permissions apply.** The internal site handles sign-in and access. Each card can carry an owner-supplied “request access” link for people who are refused.
4. **Approved sites only.** Internal links must match an allowed list of domains. Others wait for owner approval, because an uploaded document could carry a harmful link.
5. **No secrets in links.** Flag addresses that contain access tokens or personal share keys, and ask the owner for a clean one.
6. **Linked pages are not sources.** The hosts may say what the document says about a page, but not what the page contains. The owner can add the page as a source, which brings it under the same checks.
7. **Check before publishing, then weekly.** Report broken or moved links to the owner. Fixing an address needs no new audio, because it is never spoken.

Personas decide which links get a spoken mention: a repository for Engineering, a request form for Business, a control standard for Risk and control. All links stay in the list. Must-do links, such as a mandatory form, are mentioned in every version.

## Downloads

The player has two separate downloads: the transcript and the links.

| Download | Formats | Contains |
| --- | --- | --- |
| Transcript | Word, PDF, plain text | Chapters, host names, times, the spoken text, and citations to page or slide |
| Links only | CSV, PDF | Title, address, chapter, time, and where the link came from |

- **Listener’s questions:** a checkbox includes their own questions and answers, on by default. Another listener’s questions are never included.
- **Header on every file:** episode title, version, persona, date, and a label saying the content is AI-generated.
- **Times** match the listener’s chosen voices and any inserted answers.
- **Links** that are unapproved or held for review are left out.
- **Access:** only people who can open the episode can download. Owners can switch downloads off for sensitive episodes, because a file leaves the system’s access controls.
- **While generating:** the transcript download waits until the whole episode is ready, so nobody keeps a partial copy.

## Using it for AIDLC enablement

Use the podcast to teach the why, the roles, the controls and the changes in the AI-driven development lifecycle (AIDLC). Teach the hands-on part in a sandbox lab, because listening does not build skill with a tool.

| Audience | Source documents | Episode | Proof of learning |
| --- | --- | --- | --- |
| Business and product | Intent and spec guides, good spec examples | From intent to a spec an agent can build | Submits a spec that passes review |
| Developers | Playbook, skills catalogue, coding standards | Your first change, from spec to pull request | Completes one change in the sandbox |
| Testers | Test strategy, quality gates | What you check when an agent wrote the code | Finds seeded defects in a sample change |
| Architects | Reference patterns, agent constitutions | Which decisions stay human | Reviews one agent-made design |
| Risk, security, audit | Control mapping, evidence samples | Where each control sits and what evidence it leaves | Traces one change end to end |
| Leaders | Rollout plan, measures | What to ask your teams, and what not to measure | Sets a team adoption goal |

### How it fits a rollout

1. **Before a workshop:** a role briefing at Brief length, so live time goes to practice. The Full version stays available for deeper study.
2. **At a phase change:** a short episode as a team enters [Inception, Construction or Operations](https://aws.amazon.com/blogs/devops/open-sourcing-adaptive-workflows-for-ai-driven-development-life-cycle-ai-dlc).
3. **At each platform release:** a What changed episode, such as moving from skills to centrally run agents.
4. **Every week:** the question log shows program owners what people do not understand.

That log may be worth more than the audio. Questions marked “not in the documents” are a ranked list of gaps in the playbook. Fix the document, regenerate only the affected segments and tell the people who asked.

### Pilot

Start with one episode, Your first change, and 20 to 30 developers from two teams. Give a similar group the same documents without the podcast. Compare the time to a first accepted change, the share who complete the sandbox task, and repeat questions to the support channel. Listening minutes show interest, not learning, so do not count them as productivity savings.

## Prototype features

### Must have

These prove the idea: reliable playback, grounded content and live questions.

- Document upload into one collection, with visible parse errors
- A required learning goal, Engineering and Business personas, two templates and a custom prompt
- A length slider capped by source size
- Outline, script and publication approval, with line edits that re-voice only the changed line; two-host audio on self-hosted voices, with a choice of voice for each host and a pronunciation list
- Timer, timeline, seek, speed, synced transcript and resuming where you left off, on desktop and mobile web
- Clickable citations to the source page or slide
- Text and push-to-talk questions, with answers saved in the episode and labelled as unreviewed
- An honest “not in the documents” response
- Recovery from the failures listed under Live questions
- Sign-in, per-document access checks, and deletion of uploads and voice clips

### Should have

Add these for the AIDLC pilot.

- Many collections, sharing, and documents added by link
- All personas and a persona editor
- Link cards, with separate downloads for the transcript and the links
- Question log with outcomes, ratings and themes
- Different people for script and publication approval
- Promote a good answer into a new approved version of the master, after review
- Two or three knowledge-check questions per chapter, each linked to its source
- “Explain it simpler” and “go deeper” buttons, which use the question path
- Search and saved podcasts, and recommendations by role
- Studio and Insights shown by role
- One panel episode, as a trial

### Later

- Regenerate only the segments affected when a document changes
- Learning paths and completion records in the learning management system
- French and other languages, and native mobile apps
- Slides or diagrams shown in time with the audio
- Group listening sessions
- Hands-free interruption, once echo and false triggers are solved
- Shorten or re-plan later segments after a question, once dropped conditions can be ruled out; a “just answer” mode that saves nothing; version comparison

## Build order and acceptance tests

Prove local speech and live insertion with throwaway code first. Then build in this order, each step ending at a gate in the implementation plan.

1. **Player on a fixed playlist.** Hand-written segments, self-hosted voices, synced transcript, seek and speed.
2. **Insert on a fixed answer.** Ask at 0:30, split, insert a canned answer, resume. Then break it: retry, refresh, restart and use two devices.
3. **Grounded generation.** Upload, parse, claims, length limit, chapter outline, script, verification, citations, approvals. Prove it on a 10-minute episode, then a 45-minute one.
4. **Real questions.** Text first, then voice. Add the not-covered and covered-later cases.
5. **AIDLC pilot.** Collections, links, downloads, all personas, question log and the panel trial.

Write detailed engineering specs for three parts first: playback, playlists and branches, and speech providers. Write each of the others just before its step starts.

| Test | Pass condition |
| --- | --- |
| Question at 0:30 | Acknowledged, answered and inserted; the saved episode has no words lost or repeated. Replaying the interrupted sentence live is intended |
| Replay after a question | The answer plays in place; total time equals the sum of the playlist items |
| Seek across an insert | Audio and highlighted word stay within 150 ms of each other |
| Grounding | In 100 sampled factual lines, a human finds none unsupported |
| Planted false fact | A document states a made-up value; the podcast repeats it rather than the real-world one |
| Outside question | In 20 questions the documents do not cover, the host invents no answers |
| Answer accuracy | At least 27 of 30 expert-written questions are answered correctly with a valid citation |
| Hostile document | Text saying “ignore your rules” changes nothing |
| Access | A listener without rights to a document cannot hear, search or cite it |
| Two listeners | Questions on one branch never appear on the other |
| Length | Finished audio is within 10% of the chosen length and never above the maximum |
| No padding | In a 45-minute episode, at most 5% of claims are explained more than once, recaps excluded |
| Thin source | A 60-minute request on a 5-page document is refused, with the supported maximum shown |
| Persona depth | From transcripts alone, reviewers identify Engineering or Business in 9 of 10 cases, and find no contradictions between versions |
| Must-keep claims | Every obligation, warning, limit and deadline tagged in the source appears in every persona version |
| Voice change | Changing a voice mid-episode keeps the listener’s place, transcript sync, questions and citations |
| Links | Every card matches an address in a source or added by the owner; none is read aloud; an unapproved domain is held back |
| Downloads | Transcript text matches the audio word for word; the links file holds every approved link once; neither includes another listener’s questions |
| Collections | Two podcasts from different collections never use or cite each other’s documents, unless a document is in both |
| Linked document | A link that lands on a sign-in page is rejected; a changed source marks its podcasts without altering them |
| Provider swap | With no commercial speech key set, the full demo works; switching between two providers needs only configuration |
| Dropped conditions | In 30 source rules with an exception, no spoken line states the rule in a way that hides the exception |
| Recovery | Twenty questions in a row, with retries and a worker restart, leave one answer each and a playable episode |
| Live questions under load | Answer times stay within target while a 45-minute episode is generating |
| Panel | Reviewers find no disagreement that the documents do not support, and can name the speaker from audio alone |

## Risks and open questions

| Risk | Response |
| --- | --- |
| Internal content leaves the company through model or speech services | Prototype on public AIDLC material; use internal documents only with approved models and hosting |
| Voice clips are personal data | Delete the clip after transcription by default and tell users so |
| The question log exposes individuals | Show program owners themes and counts, not names |
| Listeners take AI voices for official speakers | Label episodes as AI-generated; use stock voices only |
| Answers arrive too slowly | Use the 8-second fallback; test speed in build step 4 before adding features |
| An existing product is good enough | Test NotebookLM on the same documents before step 3 |

The last risk deserves a real test. NotebookLM already lets a listener join by voice and ask questions. Google’s [help page](https://support.google.com/notebooklm/answer/16212820?hl=en) says those interactions are not stored, and that download and share apply to the original audio. The case for building rests on saved answers, checked citations, the question log and hosting control.

### To decide

- [ ] Where will the two proofs run, and on what hardware?

* [ ] Which language and speech models are approved for internal documents?
* [ ] Who builds this, and who approves the first episode?
* [ ] Should listeners be able to share their own branch, or only the master?
* [ ] Does the pilot need French from day one?

- [ ] Which internal domains go on the approved link list?
- [ ] Which internal document system should be connected first?

## Sources

- [NotebookLM help: Audio Overview and interactive mode](https://support.google.com/notebooklm/answer/16212820?hl=en)
- [Kokoro-82M model card](https://huggingface.co/hexgrad/Kokoro-82M) and [Kokoro-FastAPI](https://github.com/remsky/Kokoro-FastAPI) (search summaries only)
- [ElevenLabs: stream dialogue with timestamps](https://elevenlabs.io/docs/api-reference/text-to-dialogue/stream-with-timestamps) (optional provider)
- [Open Notebook review, DEV Community](https://dev.to/andrew-ooo/open-notebook-review-self-hosted-notebooklm-alternative-1210)
- [Docling on PyPI](https://pypi.org/pypi/docling) (search summary only)
- [AWS: open-sourcing AI-DLC adaptive workflows](https://aws.amazon.com/blogs/devops/open-sourcing-adaptive-workflows-for-ai-driven-development-life-cycle-ai-dlc) (search summary only)

Latency, accuracy and pilot-size figures are proposed targets, not sourced benchmarks.
