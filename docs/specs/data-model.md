# Data model and job steps for M8 and M9

Draft: approved when the pull request that adds it is merged. Version 0.2, 2026-12-31. 0.2 adds `line_edit`, `approval.audience` and `cut_line.chapter`, and names what `needs` holds for a failure.

This page holds every new table and every new job, so that ES-04, ES-05, ES-06, ES-07 and ES-10 do not repeat them. The specs say what the tables mean. If this page and a spec differ, tell the author: one of them is wrong.

## 1. How the parts connect

```text
collection ─< document ─< document_version ─< passage ─< quote
                                 │                         │
                                 └─< extraction ─< claim ──┘
episode ─< episode_version ── making (goal, persona, status, outline)
                 │  ├─< episode_document   the exact document versions
                 │  ├─< planned_claim      the claim ledger: which chapter explains which claim
                 │  └─< conflict, approval, line_review, cut_line
                 └── master branch ─< playlist_item ── segment_version ── line_check
```

- A **passage** is a piece of a document's text, at most 200 words, on one page or slide.
- A **quote** is an exact range of characters in one passage. **A citation in a sentence is a quote ID.** The player gets it as a key in `passages`, as today.
- A **claim** is one statement that a quote supports.
- A **line** is a segment version, as in ES-02. Nothing in ES-02 changes: an unpublished version has a master playlist, and an edit puts a new segment version in the same item.
- The hand-written samples have an `episode_version` and no `episode` or `making` row. They stay as they are, open to everyone, with their prepared answers.

## 2. Tables

IDs are UUIDs. Every table has `created_at timestamptz not null default now()`. Text columns are not empty. The application role gets `select, insert, update, delete`, except where a comment says "insert only".

```sql
-- ES-04 Documents
create table collection (
  id uuid primary key, owner_id uuid not null references listener(id), name text not null);

create table document (
  id uuid primary key, owner_id uuid not null references listener(id), name text not null);

create table collection_document (
  collection_id uuid references collection(id) on delete cascade,
  document_id   uuid references document(id) on delete cascade,
  primary key (collection_id, document_id));

create table document_version (
  id            uuid primary key,
  document_id   uuid not null references document(id) on delete cascade,
  number        int  not null,
  kind          text not null check (kind in ('pdf','docx','pptx','md','txt')),
  file_ref      text not null,              -- the original, named after its content
  state         text not null check (state in ('reading','ready','part_read','not_added')),
  problem       text,                       -- a code from ES-04 section 5, if not added
  missing       jsonb not null default '[]',-- [{"page": 4, "why": "picture_only"}]
  pages         int, words int, usable_words int,
  read_by       text,                       -- version of the reader
  confirmed_by  uuid references listener(id), confirmed_at timestamptz,
  unique (document_id, number));

create table passage (
  id                   uuid primary key,
  document_version_id  uuid not null references document_version(id) on delete cascade,
  position             int  not null,       -- reading order
  page                 int,                 -- page or slide. Null if the file has none
  heading              text,
  kind                 text not null check (kind in ('text','table','notes')),
  text                 text not null,
  left_out             text,                -- why it is not used, or null: 'contents','repeated','references'
  words                int  not null,
  embedding            real[], embedded_by text,
  search               tsvector generated always as
                         (to_tsvector('english', coalesce(heading,'') || ' ' || text)) stored,
  unique (document_version_id, position));
create index passage_search on passage using gin (search);

-- ES-05 Grounding
create table quote (                        -- insert only
  id uuid primary key, passage_id uuid not null references passage(id) on delete cascade,
  first int not null check (first >= 0), past int not null, check (first < past),
  unique (passage_id, first, past));

create table extraction (                   -- claims are read once for each document version
  id uuid primary key,
  document_version_id uuid not null references document_version(id) on delete cascade,
  made_by  text not null,                   -- model and rules version
  waiting  int  not null,                   -- batches still to do. 0 means finished
  dropped  int  not null default 0,         -- claims whose quote was not in the text
  unique (document_version_id, made_by));

create table claim (
  id uuid primary key,
  extraction_id uuid not null references extraction(id) on delete cascade,
  position   int  not null,
  statement  text not null,
  quote_id   uuid not null references quote(id) on delete cascade,
  kind       text not null check (kind in
               ('concept','step','technical_detail','outcome','number','decision','obligation')),
  must_keep  boolean not null,
  conditions jsonb not null default '[]');  -- [{"text": "unless it touches customer data", "quote_id": "..."}]

create table line_check (                   -- insert only. Also for the lines of live answers
  segment_version_id uuid primary key references segment_version(id),
  result      text not null check (result in ('passed','needs_you')),
  claim_ids   uuid[] not null default '{}',
  problems    jsonb not null default '[]',  -- [{"sentence": "s2", "code": "number", "detail": "40%"}]
  suggestion  jsonb,                        -- sentences that would pass, if there are any
  written_by  uuid references listener(id), -- null: the model
  checked_by  text not null);

-- ES-06 Episodes
create table episode (
  id uuid primary key, collection_id uuid not null references collection(id),
  owner_id  uuid not null references listener(id),
  series_id uuid, part int not null default 1,   -- series_id is the ID of part 1
  live_questions boolean not null default true,
  withdrawn_at timestamptz,
  withdrawn_why text check (withdrawn_why in ('owner','document_deleted')));

create table making (
  episode_version_id uuid primary key references episode_version(id),
  goal text not null, persona text not null, template text not null, tone text not null, request text,
  wanted_minutes int not null,
  status text not null check (status in
    ('draft','being_made','needs_you','stopped','failed','ready')),
  step   text not null check (step in ('claims','plan','outline','chapters','finish','done')),
  run    int  not null default 1,           -- goes up at every stop and continue
  needs  jsonb not null default '[]',       -- what a person must do, or why it failed (ES-06 section 8)
  limits jsonb, outline jsonb,              -- ES-06 sections 4 and 5
  made_by text not null);                   -- model and rules version

create table episode_document (
  episode_version_id uuid references episode_version(id),
  document_version_id uuid references document_version(id) on delete cascade,
  wins boolean not null default false,      -- takes precedence in a conflict
  primary key (episode_version_id, document_version_id));

create table planned_claim (                -- the claim ledger
  episode_version_id uuid references episode_version(id),
  claim_id   uuid references claim(id) on delete cascade,
  same_as    uuid,                          -- another claim that says the same
  chapter    int,                           -- null: left out
  used_in    uuid references segment_version(id),  -- the line that explains it
  primary key (episode_version_id, claim_id));

create table conflict (
  id uuid primary key, episode_version_id uuid not null references episode_version(id),
  claim_a uuid not null references claim(id) on delete cascade,
  claim_b uuid not null references claim(id) on delete cascade,
  about text not null, must_keep boolean not null,
  settled text check (settled in ('both','a','b')),
  settled_by uuid references listener(id), settled_at timestamptz);

create table pronunciation (                -- added to the list in api/speech/settings.toml
  collection_id uuid references collection(id) on delete cascade,
  word text, say text not null, added_by uuid not null references listener(id),
  primary key (collection_id, word));

-- ES-07 Review
create table episode_person (               -- who else may open it. The owner is not listed
  episode_id uuid references episode(id), listener_id uuid references listener(id),
  role text not null check (role in ('reviewer','listener')),
  primary key (episode_id, listener_id));

create table line_review (                  -- a new line has none, so an edit resets it
  episode_version_id uuid references episode_version(id),
  segment_version_id uuid references segment_version(id),
  reviewer_id uuid references listener(id),
  overruled text,                           -- why the judge was wrong, if the person overruled it
  primary key (episode_version_id, segment_version_id, reviewer_id));

create table line_edit (                    -- insert only. A person's new words for a line
  segment_version_id uuid primary key references segment_version(id),
  episode_version_id uuid not null references episode_version(id),
  written_by uuid not null references listener(id));

create table cut_line (                     -- insert only
  episode_version_id uuid references episode_version(id),
  segment_version_id uuid references segment_version(id),
  chapter int not null,
  cut_by uuid references listener(id),      -- null: the checks
  why text not null, primary key (episode_version_id, segment_version_id));

create table approval (                     -- insert only
  id uuid primary key, episode_version_id uuid not null references episode_version(id),
  kind text not null check (kind in ('outline','script','publication')),
  approver_id uuid not null references listener(id),
  audience text check (audience in ('me','shared')),  -- for publication only
  content_hash text not null);              -- counts only while it matches (ES-07 section 4)

-- ES-10 Live questions
alter table question add column step text   -- inside `preparing`
  check (step in ('finding','answering','checking','speaking'));
alter table question add column work jsonb; -- the checked answer, so a restart does not write it again

create table voice_clip (
  id uuid primary key, branch_id uuid not null references branch(id),
  audio bytea,                              -- set to null as soon as there is a result
  state text not null check (state in ('listening','heard','unsure','nothing_heard','failed')),
  text text);
```

## 3. Jobs

Jobs use `workers/queue.py` as it is. Each has a slow part, and one commit that saves its result and queues what comes next.

| Job | Pool | Work | Key | Then |
| --- | --- | --- | --- | --- |
| `read_document` | background | File to passages, quality report and state | `read:{version}` | `embed_passages`, if a search model is set |
| `embed_passages` | background | Vectors for up to 100 passages | `embed:{version}:{batch}` | Nothing |
| `extract_claims` | background | Claims from one batch, about 1,500 words | `claims:{extraction}:{batch}` | The last batch queues `plan_episode` for every podcast that waits for it |
| `plan_episode` | background | Same claims, conflicts, limits, outline | `plan:{version}:{run}` | Status `needs_you`: approve the outline |
| `write_chapter` | background | Script of one chapter: write, check, repair, save | `write:{version}:{run}:{chapter}` | Its `chapter_audio`, and the next `write_chapter` |
| `chapter_audio` | background | As today (ES-03) | `chapter:{engine}:{version}:{number}:{hash of its lines and pronunciations}:{run}` | The last one queues `finish_episode` |
| `finish_episode` | background | Coverage, length and the publish gate | `finish:{version}:{run}:{hash of all chapters}` | Status `ready` or `needs_you` |
| `check_line` | background | Checks and voices one edited line | `line:{segment version}:{run}:{hash of the pronunciations}` | `chapter_audio` for its chapter |
| `answer` | live | One question, from evidence to insert | `answer:{question}`, as today | Nothing |
| `hear_clip` | live | Speech to text | `hear:{clip}` | Nothing |
| `forget_clip` | live | Deletes a clip, 10 minutes after upload, whatever happened | `forget:{clip}` | Nothing |

**Rules for every job that belongs to a podcast**

1. Its payload has the `run` it was queued in. Its commit locks the `making` row. If the run or the status has changed, it saves nothing and queues nothing. This is how Stop works.
2. Continue adds one to `run` and queues the first step that is not finished. Finished chapters and claims are kept.
3. A job that used up its tries is `failed` in the queue. Whoever reads the podcast's status sees that, and sets `making.status` to `failed` with a reason (as `give_up_stuck` does for questions).
4. No job holds a database transaction open while it waits for a model or a voice.

**Two changes to existing code**

- `publish_if_ready` in `api/speech/audio_jobs.py` publishes an episode as soon as its audio exists. That stays true only for a version with no `making` row. Every other version is published by a person (ES-07).
- A row in `chapter_audio` can never change, but an edited line needs a new chapter file. Add a column `lines text not null default ''`, a hash of the chapter's lines in order, to its primary key. Readers take the newest row. A published version gets no more rows.

## 4. Where the code goes

`api/documents` reads and searches. `api/models` talks to the language model. `api/writing` holds claims, checks, plans and scripts. `api/review` holds approvals. `api/questions` holds the live job, evidence and answers. `api/playback/answers.py` keeps the prepared answers of the samples, and the audio and insert that both use.
