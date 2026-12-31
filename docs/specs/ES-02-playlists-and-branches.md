# ES-02: Playlists and branches

| | |
| --- | --- |
| Status | Approved by Manav Gupta. The version on `main` is the approved one |
| Version | 0.7, 2026-12-31. An event is a notice, and the player loads the playlist (D31). A copy reports a newer version. 0.6: section 8 returns the words, word times, sources and questions with the playlist, which the player could not get before (D29). 0.5 gave the order of follow-ups and of questions where chapters meet (D27) |
| Requirement prefix | BRN |
| Phase | 1 |
| Depends on | Nothing |
| Used by | ES-01 Playback, ES-10 Live questions |

## 1. Purpose

An episode is an ordered list of references to segments that never change. This spec defines that list, each listener's own copy of it, and how a question is inserted without losing the listener's place.

Phase 1 uses hand-written segments and canned answers. ES-10 adds real answers later through the same insert operation.

### Not covered

- Deciding what an answer says, or checking it (ES-10, ES-05)
- Making audio (ES-03)
- Playing audio (ES-01)
- Shortening or rewriting later segments (deferred, decision D6)
- Sharing a personal copy with someone else (open in the product spec)

## 2. Terms

| Term | Meaning |
| --- | --- |
| Segment version | A short passage by one speaker, made of whole sentences. Never edited; a change makes a new version |
| Master | The published playlist of an episode version. A branch with no listener |
| Branch | One listener's copy of a master |
| Item | One entry in a playlist: a segment version plus a range of its sentences |
| Position | A place in the episode: segment version, sentence, word |
| Thread | A question with its answer, bridge and any follow-ups |

## 3. Requirements

| ID | Requirement |
| --- | --- |
| BRN-001 | A published episode version, its chapters, segment versions and its master playlist cannot be changed or deleted by the application. Promoting an answer creates a new episode version. |
| BRN-002 | A position is a segment version, sentence ID and word index. It resolves to the same word after any insert, removal or voice change, as long as that sentence is still in the branch. |
| BRN-003 | An insert commits completely or not at all. No committed item lacks finished audio. |
| BRN-004 | Sending the same request ID again returns the first result. It never creates a second question or answer. |
| BRN-005 | A listener's change that names an old branch version is refused with the current version. The player reloads and may resend. |
| BRN-006 | Removing a question removes its follow-ups, after a warning that states how many. The remaining playlist is identical in content to one where the question was never asked. |
| BRN-007 | Splits fall only between sentences. No operation cuts or re-encodes an audio file. |
| BRN-008 | A typed question is inserted after the sentence being spoken. A spoken question is inserted before the sentence it interrupted. |
| BRN-009 | A follow-up is placed after the answer it follows and before that thread's bridge. |
| BRN-010 | An answer that arrives late is inserted where its question was asked, wherever the listener is now. |
| BRN-011 | Each committed change adds exactly one to the branch version and records one event in the same transaction. |
| BRN-012 | A player that misses events can catch up from the last version it saw, or load the full playlist. Both give the same result. |
| BRN-013 | A branch can be read and changed only by its listener. To anyone else it does not exist. |
| BRN-014 | Creating a branch copies references, never audio or segments. |
| BRN-015 | A branch allows one to four speakers, each with its own voice. |
| BRN-016 | Publishing a new version never changes, moves or deletes copies of an earlier version. Questions are not copied to the new one. |

## 4. Data

PostgreSQL. IDs are UUIDs. Times are UTC.

```sql
create table episode_version (
  id            uuid primary key,
  episode_id    uuid not null,
  number        int  not null,
  title         text not null,
  published_at  timestamptz,              -- null while in draft
  unique (episode_id, number)
);

create table chapter (
  episode_version_id  uuid not null references episode_version(id),
  number              int  not null,
  title               text not null,
  primary key (episode_version_id, number)
);

create table segment_version (
  id                  uuid primary key,
  segment_id          uuid not null,
  number              int  not null,
  speaker_id          text not null,      -- 'host_a', 'moderator', ...
  origin              text not null check (origin in ('script','acknowledgement','answer','bridge')),
  sentences           jsonb not null,     -- see 4.1
  created_at          timestamptz not null default now(),
  unique (segment_id, number)
);

create table branch (
  id                  uuid primary key,
  episode_version_id  uuid not null references episode_version(id),
  listener_id         uuid,               -- null = master
  version             int  not null default 1,
  voices              jsonb not null,      -- {"host_a": "warm", "host_b": "bright"}
  unique (id, episode_version_id)
);
create unique index one_master      on branch (episode_version_id) where listener_id is null;
create unique index one_per_listener on branch (episode_version_id, listener_id) where listener_id is not null;

create table question (
  id                  uuid primary key,
  branch_id           uuid not null references branch(id),
  request_id          uuid not null,      -- made by the player
  request_hash        text not null,
  parent_question_id  uuid,               -- on the same branch
  anchor_segment_version_id uuid not null references segment_version(id),
  anchor_sentence_id  text not null,
  anchor_word         int  not null,
  input               text not null check (input in ('text','voice')),
  text                text,
  state               text not null,      -- see section 6
  created_at          timestamptz not null default now(),
  unique (branch_id, request_id),
  unique (id, branch_id),
  foreign key (parent_question_id, branch_id) references question (id, branch_id)
);

create table playlist_item (
  id                  uuid primary key,
  branch_id           uuid not null,
  episode_version_id  uuid not null,
  order_key           text not null collate "C",
  chapter             int  not null,      -- inserted items take the chapter they land in
  segment_version_id  uuid not null references segment_version(id),
  first_sentence      int  not null,      -- included
  end_sentence        int  not null,      -- not included
  question_id         uuid,               -- on the same branch
  check (first_sentence < end_sentence),
  unique (branch_id, order_key) deferrable initially immediate,  -- so one update can rewrite keys
  foreign key (branch_id, episode_version_id) references branch (id, episode_version_id),
  foreign key (episode_version_id, chapter) references chapter (episode_version_id, number),
  foreign key (question_id, branch_id) references question (id, branch_id)
);

create table branch_event (
  branch_id           uuid not null references branch(id),
  branch_version      int  not null,
  kind                text not null,      -- 'insert','remove','voices'
  payload             jsonb not null,
  created_at          timestamptz not null default now(),
  primary key (branch_id, branch_version)
);
```

The database also refuses:

- a sentence range that goes past the end of its segment
- a chapter that the episode version does not have, or removing one that items use
- a branch without one to four speakers
- questions, events or listening progress on a master, which has no listener
- publishing an episode version whose master has no items, because it could never be repaired

A database trigger rejects updates and deletes on `segment_version`, on a published `episode_version` and its chapters, and on the items and row of its master branch. No item or chapter can be added to a published version either. The application connects with a role that does not own the tables, so it cannot switch the triggers off. This enforces BRN-001 even if application code is wrong. Permanent deletion for legal or retention reasons uses a separate administrative path, defined in ES-08.

### 4.1 Sentences

```json
[
  { "id": "s1", "words": ["A", "person", "does."], "citations": [] },
  { "id": "s2", "words": ["An", "agent", "can", "draft", "the", "spec."], "citations": ["span_41"] }
]
```

- Words come from splitting the approved script on whitespace. Punctuation stays with its word.
- Sentence IDs are unique within a segment version. Array order is speaking order.
- `first_sentence` and `end_sentence` are positions in this array.

### 4.2 Position

```json
{ "segment_version_id": "0d2f...", "sentence_id": "s2", "word": 3 }
```

`word` counts from 0. No interface in this spec accepts seconds as a position. ES-01 turns a position into a time using the timings of the chosen voice.

## 5. Rules that always hold

These are checked by tests after every operation (section 10).

1. **Script intact.** Script items in order, with their ranges joined, contain every master sentence once, in master order.
2. **Audio present.** Every item has at least one finished render for its segment version. It may be in the previous voice while a new one renders.
3. **Threads together.** The items of a thread are next to each other, and its bridge is last.
4. **Versions count up.** Branch versions rise by one, with one event for each.
5. **No empty items.** Every item has at least one sentence.

## 6. Question states

| State | Meaning | Can move to |
| --- | --- | --- |
| `captured` | Stored with its anchor | `preparing`, `cancelled`, `failed` |
| `preparing` | Answer or audio in progress | `inserted`, `not_covered`, `text_only`, `cancelled`, `failed` |
| `inserted` | In the playlist | `removed` |
| `not_covered` | The documents do not answer it; nothing inserted | none |
| `text_only` | Checked text exists but its audio failed | `preparing`, `removed` |
| `cancelled` | Stopped by the listener; nothing inserted | none |
| `failed` | Could not finish; nothing inserted | `preparing` on retry |
| `removed` | Taken out by the listener | none |

ES-10 divides `preparing` into retrieving, answering, verifying and rendering. Those details do not change this spec. Phase 1 uses every state with canned results.

A cancel that arrives after the insert commits returns `inserted`. The player then offers removal.

## 7. Operations

### 7.1 Open a branch

The first time a listener opens an episode version, copy the master's items to a new branch with new item IDs. Two devices opening at once get the same branch, through the unique index.

A listener who already has a copy of an earlier version keeps it. Opening the new version makes a second copy with no questions (decision D19).

### 7.2 Ask

1. Check that the listener owns the branch.
2. Look up the request ID. If it exists with the same content, return that question (BRN-004). If the content differs, refuse with `request_id_reused`.
3. If the named branch version is old, refuse with `stale_branch` (BRN-005).
4. Check that the anchor is in the branch. If not, refuse with `anchor_not_found`.
5. Store the question as `captured` and return its ID. This does not change the branch version.

The player keeps the question text until the server confirms it. After `stale_branch` it reloads the playlist and resends with the same request ID, without asking the listener to type again.

### 7.3 Insert

The server runs this when an answer is ready. It takes the question and an ordered list of new segment versions: acknowledgement, answer, bridge. The acknowledgement is two segment versions: a ready-made opening line, such as "We have a question", and the question as a host says it. If the second could not be made, the acknowledgement is the opening line alone. The listener's original words are stored as text on the question record and have no audio. A follow-up has no bridge of its own.

**Before the transaction**

1. Render each segment, store the file, and check its checksum and timings.
2. Register each render as finished (ES-03).

**In one transaction**

1. Lock the branch row.
2. Read the question. If its state is not `preparing`, stop without changes.
3. Confirm a finished render exists for every new segment version.
4. Find the insertion point:

| Case | Insertion point |
| --- | --- |
| Follow-up | After the last answer item in the parent's thread, before its bridge |
| Typed | After the anchor sentence |
| Spoken | Before the anchor sentence |

5. If that point is inside an item, replace the item with two items covering the two sentence ranges. Both point to the same segment version.
6. Add the new items with order keys between their neighbours.
7. Set the question to `inserted`, add one to the branch version, and write the event.

**After commit**, send the event to connected players.

The insert does not compare branch versions, because the anchor is stable. Two answers that finish at the same time wait for the lock and both succeed. If two questions share an insertion point, the earlier `created_at` goes first. Where that point is between two chapters, the earlier chapter's questions go before the later chapter's. Follow-ups to one question play in `created_at` order, each followed by its own follow-ups.

Every question gets new segment versions, also for ready-made opening and bridge lines. Those may share one audio file (ES-03). A segment version used twice in a playlist would make a position mean two places.

**Example.** The segment has sentences `s1` to `s4`. The listener types a question during `s2`.

```text
before:  [seg 2: s1-s4]
after:   [seg 2: s1-s2] [acknowledgement] [answer] [bridge] [seg 2: s3-s4]
```

If the question had been spoken, the split would fall before `s2`, so `s2` plays in full afterwards.

### 7.4 Remove

1. Require the current branch version.
2. If the question has follow-ups and the request does not say `include_followups`, refuse with `has_followups` and the count.
3. In one transaction, delete the thread's items. When removing only a follow-up, delete only its items and those of its own follow-ups.
4. Join neighbouring items that share a segment version and have touching ranges.
5. Set the questions to `removed`, add one to the version, write the event.

If the listener was inside the removed answer, the player moves to the first sentence after it.

### 7.5 Change voices

1. Require the current branch version.
2. Store the new voices, add one to the version, write the event.
3. Request missing renders, starting at the listener's position and going forward, then the earlier part.

Playlist items do not change. Until a render in the new voice is finished, the playlist returns the previous one (ES-03).

### 7.6 Promote an answer

Outside phase 1, but the model must allow it. Promotion creates a new episode version whose master includes the reviewed answer. Existing branches stay on the version they were made from.

## 8. Interface

JSON over HTTPS. Every call needs a signed-in user.

| Call | Purpose |
| --- | --- |
| `POST /episode-versions/{id}/branch` | Open or return the listener's branch |
| `GET /branches/{id}/playlist` | Full playlist at its current version |
| `POST /branches/{id}/questions` | Ask |
| `GET /questions/{id}` | State and result |
| `POST /questions/{id}/cancel` | Cancel |
| `POST /questions/{id}/retry` | Retry after `failed` or `text_only` |
| `DELETE /questions/{id}?branch_version=&include_followups=` | Remove |
| `PUT /branches/{id}/voices` | Change voices |
| `GET /branches/{id}/events` | Server-sent events |
| `GET /episodes` | The newest published version of each episode, with this listener's progress |

Saving and reading the listener's place is in ES-01 section 7.

### Ask

```json
{
  "request_id": "5b0c1c1e-...",
  "branch_version": 6,
  "input": "text",
  "text": "What counts as a standard change?",
  "anchor": { "segment_version_id": "0d2f...", "sentence_id": "s2", "word": 3 },
  "parent_question_id": null
}
```

Returns `202` with `{ "question_id": "...", "state": "captured" }`.

### Playlist

```json
{
  "branch_id": "...",
  "version": 7,
  "episode_version_id": "...",
  "newer_version_id": null,
  "title": "Your first change, from spec to pull request",
  "chapters": [
    { "number": 1, "title": "Write the spec",
      "audio": { "url": "...", "starts": { "0d2f...": 3120 } } }
  ],
  "voices": { "host_a": "warm", "host_b": "bright" },
  "items": [
    {
      "id": "...",
      "segment_version_id": "0d2f...",
      "speaker_id": "host_a",
      "origin": "script",
      "chapter": 1,
      "sentences": [0, 2],
      "question_id": null,
      "reviewed": true,
      "render": { "id": "...", "url": "...", "voice": "warm", "duration_ms": 18400,
        "sentences": [ "the sentences of the timings file, ES-03 section 5" ] }
    }
  ],
  "segments": { "0d2f...": [ "its sentences, section 4.1" ] },
  "passages": { "span_41": { "source": "...", "page": 6, "text": "...", "url": "..." } },
  "suggestions": ["What counts as a standard change?"],
  "questions": [ "every question on this copy, as GET /questions/{id} returns it" ]
}
```

`reviewed` is false for every live answer. Audio addresses are short-lived and tied to the listener. A chapter's `audio` is its script in one file, and `starts` gives the place of each line in milliseconds. It is null while the file for the chosen voices does not exist. Word times come with the playlist, so opening an episode does not need one more request for each line.

Until documents have tables (ES-04), `passages` and `suggestions` come from the hand-written episode.

A question has its `state`, `text`, `anchor` and `result`. For `not_covered`, the `result` gives the reason, and `say` lists what the hosts say, with audio. None of that joins the playlist.

### Events

The stream ends within 10 seconds of the listener signing out. An event is a notice that the copy has a new version. The player then loads the playlist, unless it already has that version (decision D31).

```text
id: 7
event: change
data: {"version": 7, "kind": "insert"}
```

The event ID is the branch version. A new player says which version it has with `?seen=6`. A reconnecting player sends `Last-Event-ID`. Both receive everything after it. The server ends a stream after 5 minutes, and the browser connects again.

Changes to a question's state are sent on the same stream as `question` messages, with `question_id` and `state`. They carry no branch version and are not replayed. After a reconnect the player reads `GET /questions/{id}` for anything it is waiting on.

### Errors

| Code | HTTP | Player response |
| --- | --- | --- |
| `stale_branch` | 409 | Reload, then resend with the same request ID |
| `request_id_reused` | 422 | Bug: report it, keep the text, use a new ID |
| `anchor_not_found` | 409 | Reload; if it fails again, use the nearest sentence still present |
| `too_many_waiting` | 429 | Three questions on this copy are still being prepared. Send it later |
| `has_followups` | 409 | Ask the listener, then resend with `include_followups=true` |
| `not_found` | 404 | Also returned when the listener lacks access |

## 9. Failures

| What goes wrong | Result |
| --- | --- |
| Process stops while rendering | Question stays `preparing`; the job is picked up again (ES-09) |
| Process stops after storing audio, before commit | Nothing inserted; unused files are removed after 24 hours |
| Process stops after commit, before sending the event | The event is already stored; players receive it on reconnect |
| Database unavailable | Asking fails with a clear message; playback of loaded audio continues |
| Order keys grow too long | Keys are rewritten in the same transaction; item IDs stay the same |
| Question stuck in `captured` or `preparing` for 2 minutes | Set to `failed` when the copy is next read; the listener may retry |

## 10. Tests

| Test | Covers | Method |
| --- | --- | --- |
| T-BRN-01 | 001 | Attempt every update and delete on a published version through the application's database role; all are refused |
| T-BRN-02 | 002, 007 | Property test: 1,000 random sequences of insert, remove and voice change. After each step, check section 5 and that saved positions give the same word |
| T-BRN-03 | 003 | Stop the process at each numbered step in 7.3. Restart, and check section 5 |
| T-BRN-04 | 004 | Send one request 10 times, some at once; expect one question and one answer. Repeat with changed text; expect `request_id_reused` |
| T-BRN-05 | 005 | Two clients on version 6. The first changes voices; the second is refused, reloads and succeeds |
| T-BRN-06 | 006 | Insert a question with two follow-ups, remove it, compare with the original playlist |
| T-BRN-07 | 008 | Ask at the first, middle and last sentence of a segment, typed and spoken; compare with a table of expected ranges |
| T-BRN-08 | 009 | Ask a follow-up during an answer and another after it; check order and bridge |
| T-BRN-09 | 010 | Ask, seek to chapter 3, then finish the answer; it lands at the original place |
| T-BRN-10 | 011, 012 | Drop random events; the player's playlist equals a fresh load |
| T-BRN-11 | 013 | Another signed-in user calls every endpoint with a known branch ID; every call returns 404 |
| T-BRN-12 | 014 | Open 100 branches of one episode; no new segments or audio are stored |
| T-BRN-13 | 015 | Run T-BRN-02 with four speakers |
| T-BRN-15 | 016 | Publish version 2; every item, question and saved position in a version 1 copy is unchanged |
| T-BRN-14 | Gate | Twenty questions in a row with retries and one restart; one answer each, episode plays to the end |

## 11. Open points

| Point | Default until decided |
| --- | --- |
| How long to keep events for replay | 30 days |
| Largest number of questions on one branch | No limit; test with 50 |
| Whether a listener may start over from the original | Yes, by removing all questions; no separate feature |

## 12. Differences from the product spec's first draft

- Items use sentence ranges, not word ranges, because every split falls between sentences.
- Late answers always go where the question was asked. An earlier rule put them at the next segment boundary, which conflicted with ASK-003. The product spec now matches this one.
