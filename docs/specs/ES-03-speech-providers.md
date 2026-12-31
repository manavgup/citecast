# ES-03: Speech providers

| | |
| --- | --- |
| Status | Approved by Manav Gupta. The version on `main` is the approved one |
| Version | 0.6, 2026-12-31. Section 11 names the engine that is used for speech-to-text. How a second engine is set up, how good estimated word times are (section 4), when a chapter moves to the fallback or needs a person (section 9), how finished lines are checked by listening (section 10), and the contract for speech-to-text, with SPK-016 to SPK-018 (section 11). 0.5: Kokoro runs inside the worker instead of as a separate service (D28). The key includes the script, and chapter files are described |
| Requirement prefix | SPK |
| Phase | 1 for speech; 3 for speech-to-text (section 11) |
| Depends on | Nothing |
| Used by | ES-01 Playback, ES-02 Playlists, ES-06 Episodes, ES-10 Live questions |

## 1. Purpose

Turn a checked line into audio with a time for every word. The product must do this on its own servers, and changing the speech engine must be a configuration change.

### Not covered

- Writing or checking scripts
- Cloning real voices, which the product forbids
- Languages other than English
- Emotion tags or any feature only one provider has

## 2. Requirements

| ID | Requirement |
| --- | --- |
| SPK-001 | Rendering works with no commercial speech key and no outside network. |
| SPK-002 | Every provider returns audio, a time for each word, the text it spoke, its model version and a checksum. |
| SPK-003 | Changing one speaker's voice renders only that speaker's lines. |
| SPK-004 | The system never switches to a commercial provider by itself. |
| SPK-005 | Changing provider needs configuration only. No code outside the adapter names a provider. |
| SPK-006 | Every word in the script has a start and end time. Times never go backwards. |
| SPK-007 | The displayed transcript is the segment's script, unchanged. The text sent to the engine is stored beside it. |
| SPK-008 | A pronunciation list applies to every voice and provider. Changing an entry re-renders only the lines that contain it. |
| SPK-009 | Finished audio is never changed. The same inputs return the stored file. |
| SPK-010 | Live lines never wait behind bulk rendering. |
| SPK-011 | If a provider fails during a chapter, all speakers in the unfinished part move to the fallback together. |
| SPK-012 | Opening and bridge lines are ready in every offered voice before that voice can be chosen. |
| SPK-013 | Only listed, licensed stock voices can be used. Speakers in one episode have different voices. |
| SPK-014 | Every file meets the audio format in section 6. |
| SPK-015 | A line whose audio drops or changes words is caught by a sampled check and reported. |
| SPK-016 | Speech-to-text runs on our own machine and needs no outside network. A recording is never sent anywhere. |
| SPK-017 | Every transcriber returns the text, and whether it is sure if it can tell. Changing it needs configuration only. |
| SPK-018 | If the transcriber cannot tell how sure it is, a word that the episode's documents do not use makes the text unsure. |

## 3. Provider contract

```python
class SpeechProvider(Protocol):
    def capabilities(self) -> Capabilities: ...
    def synthesize(self, request: SpeechRequest) -> SpeechResult: ...

@dataclass(frozen=True)
class Capabilities:
    provider: str                 # "kokoro"
    model_version: str            # exact pinned version
    commercial: bool              # true if text leaves our servers to a paid service
    max_characters: int
    word_timings: bool
    voices: tuple[str, ...]       # the provider's own voice names

@dataclass(frozen=True)
class SpeechRequest:
    spoken_text: str              # after normalization
    voice: str                    # the provider's own voice name
    deadline_ms: int

@dataclass(frozen=True)
class SpeechResult:
    audio: bytes                  # WAV
    sample_rate_hz: int
    duration_ms: int
    tokens: tuple[Token, ...] | None   # spoken token, start_ms, end_ms
    provider: str
    model_version: str
```

- One request holds one speaker's text. No adapter receives a whole dialogue.
- Speed is always normal. The player changes speed.
- An adapter does not retry, cache or choose a fallback. The render service does.

### Errors

| Error | Retry | Example |
| --- | --- | --- |
| `Unavailable` | Yes | Service down or timed out |
| `Rejected` | No | Unknown voice, text too long |
| `BadOutput` | Once | Empty audio, times that go backwards |

### Adapters in phase 1

| Adapter | Use |
| --- | --- |
| `kokoro` | Default. The model runs inside the worker, with no service and no network (D28) |
| `openai_compatible` | Any other server with the same style of endpoint; proves the contract |
| `fake` | Tests: predictable tones and exact timings |

`openai_compatible` calls `/v1/audio/speech` on a server of our own. `SPEECH_ADDRESS` gives its address and `SPEECH_MODEL` its exact model. The address must be plain `http` on this machine or a private network. Anything else counts as commercial and is refused, and the adapter never connects to it. It sends no key, uses no proxy and follows no redirect.

ElevenLabs or a cloud provider can be added later as adapters. None is needed for any gate.

## 4. Rendering a segment

```mermaid
flowchart TD
  A[Segment version that passed its checks] --> B[Normalize and apply pronunciations]
  B --> C{Stored already?}
  C -- Yes --> H[Return stored render]
  C -- No --> D[Provider adapter]
  D --> E[Word times: from provider or aligner]
  E --> F[Set loudness, silence and format]
  F --> G[Check, store, mark finished]
  G --> H
```

Audio is made after a line passes the automatic checks and before a person approves the script, so the reviewer can listen (decision D20). Until publication, only the creator and reviewers can fetch it. Editing a line makes a new segment version and renders only that one.

1. Split text longer than `max_characters` between sentences, and join the audio before step E.
2. If the provider gives no word times, estimate them from the audio and spoken text: match its pauses to the punctuation, then give each word its share of the sound between two pauses.
3. Mark a render finished only after its file is stored and its checksum is read back. ES-02 depends on this.

**Estimated times miss the 150 ms rule.** They were compared with Kokoro's own times. The word lengths were fitted to the 200 test lines, so only the two sample episodes are a fair test.

| Start of a word | Words | Within 150 ms | Within 300 ms | Middle error |
| --- | --- | --- | --- | --- |
| Rule | | 95% | | |
| Two sample episodes | 896 | 89% | 99% | 52 ms |
| 200 test lines, used for fitting | 1,870 | 91% | 99% | 46 ms |

The highlight is therefore sometimes a word early or late with an engine that gives no times. Kokoro is not affected. A real aligner (M4.5) is needed before such an engine becomes the default.

## 5. Text, words and times

One script word can become several spoken ones.

| Script word | Sent to the engine | Time for the script word |
| --- | --- | --- |
| `CI/CD` | "C I C D" | Start of "C" to end of the last "D" |
| `$1.2M` | "one point two million dollars" | The whole phrase |
| `don't` | "don't" | Itself |

Normalization returns the spoken text and a map from each script word to its spoken tokens. If a token cannot be matched, share the time between its neighbours and record a warning. More than 2% of unmatched words in a segment is `BadOutput`.

Nothing is guessed. What can be read in two ways fails too, such as "In May 5 people", an amount in brackets, or a Roman numeral. One rule to know: a plain number from 1900 to 2099 is read as a year, so an amount needs its comma ("2,026"). A number or sign that no rule covers, or a word the engine has no pronunciation for, fails the line. A person then adds it to the pronunciation list.

### Pronunciation list

```yaml
version: 3
entries:
  - { word: "AIDLC", say: "AI-DLC" }
  - { word: "CI/CD", say: "C I C D" }
  - { word: "YAML",  say: "yammel" }
  - { word: "OIDC",  say: "O I D C" }
```

Each entry is for one whole word. Entries use plain respelling so they work with any provider. Do not write a separate capital A: Kokoro reads it as "uh". An adapter may accept phonetic spelling as an extra, but nothing depends on it.

### Timings file

```json
{
  "duration_ms": 18400,
  "master_ref": "the WAV that the player's file was made from",
  "sentences": [
    { "id": "s1", "start_ms": 40, "words": [[40, 180], [180, 520], [520, 930]] }
  ]
}
```

Words appear in script order, so `words[3]` is word 3 of the position in ES-02.

## 6. Audio format

| Property | Value | Status |
| --- | --- | --- |
| Stored master | WAV, mono, 24 kHz, 16-bit | Fixed |
| Sent to the player | One compressed format that all four browsers and both phones play | Proof B chooses |
| Loudness | -16 LUFS, within 1 | Proposed |
| Peak | No higher than -1 dBTP | Proposed |
| Silence at the start | At most 50 ms | Proposed |
| Silence at the end | 150 ms, longer after a chapter | Proposed |

Compressed formats can add silence at each end of a file. Timings must refer to the file the player receives, not the master.

## 7. Voices

The app stores neutral names. Configuration maps each to a provider's voice.

```yaml
speech:
  provider: kokoro
  fallback: null            # no fallback unless an administrator sets one
  allow_commercial: false
  voices:
    warm:   { label: "Warm, steady",    kokoro: "<voice id>" }
    bright: { label: "Bright, curious", kokoro: "<voice id>" }
```

- Voice IDs are chosen by listening during proof A, then pinned.
- Offer about six voices. A voice appears only if the active provider has a mapping and its fixed lines are ready (SPK-012).
- The start-up check fails if two speakers in the default set share a voice, or a licence record is missing.

### Allowing a commercial provider

All three must be true: `allow_commercial` is on, the provider is named as `provider` or `fallback`, and its key is present. An administrator makes the change, and it is recorded. A key found in the environment does nothing by itself.

## 8. Storing and reusing renders

The key is a hash of: the script's words, spoken text, provider, model version, provider voice, normalizer version and audio format version. The script is included because the times are for its words.

```sql
create table audio_render (
  id                  uuid primary key,
  segment_version_id  uuid not null,
  voice               text not null,        -- neutral name
  provider            text not null,
  model_version       text not null,
  cache_key           text not null,
  script_text         text not null,
  spoken_text         text not null,
  file_ref            text,
  timings_ref         text,
  duration_ms         int,
  checksum            text,
  state               text not null check (state in ('queued','rendering','finished','failed')),
  error               text,
  created_at          timestamptz not null default now()
);
create unique index one_render on audio_render (segment_version_id, cache_key);
```

A finished render must have its file, timings, length and checksum. The database then refuses to change or delete it (SPK-009).

A render is written once, when it is finished. Work in progress is in the job queue, so `queued` and `rendering` are not used yet.

**Chapter files.** When every line of a chapter is ready, their WAV masters are joined into one file for the player (ES-01 section 3.2), with 120 ms more silence where the speaker changes. `chapter_audio` keeps one row for each chapter, set of voices and provider. An episode is published when all its chapter files exist.

Two segments with the same key may share a file. Access is always checked against the segment, never the file or key, so sharing gives nobody extra access. The pronunciation list needs no place in the key, because it changes the spoken text.

## 9. Queues and failure

| | Live | Bulk |
| --- | --- | --- |
| Used for | Answers, and lines just ahead of the listener after a voice change | Episodes, the rest of a voice change |
| Worker pool | Reserved | Separate |
| Deadline for a line | 5 seconds | 60 seconds |
| Tries | 2 | 3, with growing delays |
| After the last try | Text only (ES-02) | Fallback if set, otherwise the chapter shows "Needs you" |

Separate workers are not enough if both use one speech server. Run a second speech process for live lines, or cap bulk requests so that one slot is always free. Proof A measures which the hardware can support.

**Which errors are tried again.** `Unavailable` is tried again as the table says. For bulk work the delays are 5 and 20 seconds. `BadOutput` is asked for once more at once. `Rejected` is not tried again.

**Fallback.** `SPEECH_FALLBACK`, or `fallback` in the settings, names another engine. It needs a voice for every voice we offer. Keep finished chapters. Re-render the unfinished chapter from its start with the fallback, for every speaker. The next chapter tries the usual engine first. Prepared answers and a change of voices move as a whole too. If no fallback is set, stop and say so.

A `Rejected` line never moves to the fallback, because the fault is in the line, and another engine might guess. A person changes the line or the pronunciation list.

**Needs a person.** `GET /episode-versions/{id}/audio` says for each chapter, and for the prepared answers, `ready`, `making` or `needs_you` with a reason: `engine_unavailable`, `bad_audio`, `line_refused`, `engine_not_allowed` or `worker_failed`. The worker's log names the line. Queueing the episode again makes only what is missing.

**Playing it.** A chapter's words are timed by the engine that made its file, even if another engine has also spoken some of its lines.

## 10. Checks

| Check | When |
| --- | --- |
| Audio is not empty, silent or cut off; length is plausible for the word count | Every render |
| Every script word has a time, in order | Every render |
| Loudness, peak and silence are in range | Every render |
| Transcribe and compare with the spoken text | Every live answer in phase 3 if time allows; 5% of bulk lines; every line with a number or a must-keep rule |

A mismatch in a number, a name or a negative such as "not" or "unless" fails the line. Other small differences are only recorded, because the transcriber makes mistakes too. A missing word that carries meaning, or one replaced by a quite different word, fails too.

`python -m tools.listen_back` makes this check on the finished lines and names those that need a person. It is run by hand, and the worker does not hold a line back yet. The transcriber is Whisper small.en through sherpa-onnx (Apache-2.0). It runs on this machine and is an optional development dependency, because it adds about 640 MB to download. `make listener` fetches it. Must-keep rules are added when scripts have them (phase 2).

## 11. Speech-to-text (phase 3)

One short recording goes in, and text comes out. ES-10 section 11 says when it is used and how the recording is deleted.

```python
class Transcriber(Protocol):
    def hear(self, sound: bytes) -> Heard: ...   # 16-bit, mono, 16 kHz

@dataclass(frozen=True)
class Heard:
    text: str                     # empty if there was no speech
    sure: bool | None             # None if the engine cannot tell
```

| Adapter | Use |
| --- | --- |
| `whisper` | Default. Whisper small.en through sherpa-onnx, inside the live worker, with files fetched once by `make listener`. Section 10 uses the same one, so there is no other dependency |
| `fake` | Tests. The result depends only on the clip |

- `TRANSCRIBER` chooses one, or `none`. If its files are missing, voice questions are off and typing works.
- A clip is WebM or MP4 as the browser records it, at most 30 seconds and 5 MB, because Whisper hears 30 seconds at once. `ffmpeg` turns it into 16 kHz mono in memory, with a limit of 5 seconds. Anything else is `Rejected`.
- A silent clip has no speech, and neither has a text such as "(water running)".
- **Sure.** This engine gives no probabilities. The text then counts as sure only if the episode's documents use all of its words that mean something, and it has no number and no word such as "not". Otherwise the listener sees it first.
- It takes no hints, so a name in the documents can be written wrongly. The rule above then asks the listener.
- Errors are those in section 3. A clip and its text are never logged.

## 12. Tests

| Test | Covers | Method |
| --- | --- | --- |
| T-SPK-01 | 001 | Start from stored model files, with no network at all and no keys; make the sound of a full episode |
| T-SPK-02 | 002, 006 | One shared contract suite run against every adapter, 200 lines including numbers, acronyms and quotes |
| T-SPK-03 | 003, 009 | Render, change one voice; count provider calls and compare checksums of untouched files |
| T-SPK-04 | 004 | Put a commercial key in the environment and stop the local service; no outside request is made |
| T-SPK-05 | 005 | Switch between `kokoro` and `openai_compatible` by configuration; the suite passes. Search the code for provider names outside adapters |
| T-SPK-06 | 007 | The transcript equals the script exactly for 200 lines |
| T-SPK-07 | 008 | Change one entry; only lines with that word render again |
| T-SPK-08 | 010 | Queue a 45-minute episode, then send 20 live lines; all meet the deadline |
| T-SPK-09 | 011 | Stop the provider mid-chapter, with a fallback set and without |
| T-SPK-10 | 012, 013 | Missing fixed lines, a missing licence or a shared voice each stop the voice being offered |
| T-SPK-11 | 014 | Every file is measured when it is made, and refused if it is out of range. 200 lines in the real voices pass on every PR. 45 minutes of lines, in every voice, are measured once for each engine |
| T-SPK-12 | 015 | Plant 20 faulty renders with missing words, wrong numbers and a dropped "not"; all are caught when checked |
| T-SPK-13 | 016, 017, 018 | One suite for every transcriber, with no network: three clips made by our own voices, one silent clip and one damaged clip. |

## 13. What proof A must answer

| Question | Affects |
| --- | --- |
| Does Kokoro render at least 3 times faster than playback on the chosen hardware? | Early playback, section 9 |
| Are its word times within 150 ms, or is the aligner needed? | Section 4 |
| Can its own normalization be turned off? | Section 5 |
| Which voices stay pleasant for 45 minutes? | Section 7 |
| Can one machine serve live and bulk rendering together? | Section 9 |

Kokoro's licence comes from its published pages. The library that turns words into sounds is Misaki (Apache-2.0). The proofs used eSpeak, which is GPL and must not be used in the product.

## 14. Open points

| Point | Default until decided |
| --- | --- |
| Hardware for production speech | The cloud machine used for the proofs (decision D1) is slightly too slow |
| Word aligner | Not needed for Kokoro. Needed for engines that give no times (section 4) |
| Which size of transcriber fits the live worker | The smallest English one. Measure it with T-ASK-17 |
| How long to keep audio nobody plays | Keep; review in ES-08 |
