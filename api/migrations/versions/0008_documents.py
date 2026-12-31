"""Documents, their passages, and the claims made from them (docs/specs/data-model.md, section 2).

Numbers for search by meaning are in an ordinary column, so no extension is needed.
"""

from alembic import op

revision: str = "0008"
down_revision: str | None = "0007"

TABLES = [
    "line_check",
    "claim",
    "extraction",
    "quote",
    "passage",
    "document_version",
    "collection_document",
    "document",
    "collection",
]


def upgrade() -> None:
    op.execute("""
create table collection (
  id          uuid primary key,
  owner_id    uuid not null references listener(id),
  name        text not null check (name <> ''),
  created_at  timestamptz not null default now()
);
create index collection_owner on collection (owner_id);

create table document (
  id          uuid primary key,
  owner_id    uuid not null references listener(id),
  name        text not null check (name <> ''),
  created_at  timestamptz not null default now()
);
create index document_owner on document (owner_id);

create table collection_document (
  collection_id  uuid not null references collection(id) on delete cascade,
  document_id    uuid not null references document(id) on delete cascade,
  created_at     timestamptz not null default now(),
  primary key (collection_id, document_id)
);

create table document_version (
  id            uuid primary key,
  document_id   uuid not null references document(id) on delete cascade,
  number        int  not null check (number > 0),
  kind          text not null check (kind in ('pdf', 'docx', 'pptx', 'md', 'txt')),
  file_ref      text not null check (file_ref <> ''),
  state         text not null check (state in ('reading', 'ready', 'part_read', 'not_added')),
  problem       text,
  missing       jsonb not null default '[]' check (jsonb_typeof(missing) = 'array'),
  pages         int,
  words         int,
  usable_words  int,
  read_by       text,
  confirmed_by  uuid references listener(id),
  confirmed_at  timestamptz,
  created_at    timestamptz not null default now(),
  unique (document_id, number),
  check ((state = 'not_added') = (problem is not null))
);
create index document_version_file on document_version (file_ref);

create table passage (
  id                   uuid primary key,
  document_version_id  uuid not null references document_version(id) on delete cascade,
  position             int  not null check (position >= 0),
  page                 int,
  heading              text check (heading <> ''),
  kind                 text not null check (kind in ('text', 'table', 'notes')),
  text                 text not null check (text <> ''),
  left_out             text check (left_out in ('contents', 'repeated', 'references')),
  words                int  not null check (words > 0),
  embedding            real[],
  embedded_by          text,
  search               tsvector generated always as
                         (to_tsvector('english', coalesce(heading, '') || ' ' || text)) stored,
  created_at           timestamptz not null default now(),
  unique (document_version_id, position),
  check ((embedding is null) = (embedded_by is null))
);

-- The text that was read never changes (DOC-006). Only its numbers for search are added later.
create function protect_passage() returns trigger language plpgsql
set search_path = public, pg_temp as $$
begin
  if (new.id, new.document_version_id, new.position, new.page, new.heading, new.kind, new.text,
      new.left_out, new.words)
     is distinct from (old.id, old.document_version_id, old.position, old.page, old.heading,
      old.kind, old.text, old.left_out, old.words) then
    perform refuse('The text of a document');
  end if;
  return new;
end $$;
create trigger protect_passage before update on passage
  for each row execute function protect_passage();

-- An exact range of characters in a passage. A sentence cites one of these.
create table quote (
  id          uuid primary key,
  passage_id  uuid not null references passage(id) on delete cascade,
  first       int  not null check (first >= 0),
  past        int  not null,
  created_at  timestamptz not null default now(),
  check (first < past),
  unique (passage_id, first, past)
);

create table extraction (
  id                   uuid primary key,
  document_version_id  uuid not null references document_version(id) on delete cascade,
  made_by              text not null check (made_by <> ''),
  waiting              int  not null check (waiting >= 0),
  dropped              int  not null default 0 check (dropped >= 0),
  created_at           timestamptz not null default now(),
  unique (document_version_id, made_by)
);

create table claim (
  id             uuid primary key,
  extraction_id  uuid not null references extraction(id) on delete cascade,
  position       int  not null check (position >= 0),
  statement      text not null check (statement <> ''),
  quote_id       uuid not null references quote(id) on delete cascade,
  kind           text not null check (kind in ('concept', 'step', 'technical_detail', 'outcome',
                   'number', 'decision', 'obligation')),
  must_keep      boolean not null,
  conditions     jsonb not null default '[]' check (jsonb_typeof(conditions) = 'array'),
  created_at     timestamptz not null default now(),
  unique (extraction_id, position)
);
create index claim_quote on claim (quote_id);

-- What the checks said about a line, in the script or in a live answer. It never changes.
create table line_check (
  segment_version_id  uuid primary key references segment_version(id),
  result              text not null check (result in ('passed', 'needs_you')),
  claim_ids           uuid[] not null default '{}',
  problems            jsonb not null default '[]' check (jsonb_typeof(problems) = 'array'),
  suggestion          jsonb,
  written_by          uuid references listener(id),  -- null: the model
  checked_by          text not null check (checked_by <> ''),
  created_at          timestamptz not null default now()
);

grant select, insert, update, delete on collection, document, collection_document,
  document_version, passage, extraction, claim to citecast_app;
grant select, insert on quote, line_check to citecast_app;
""")


def downgrade() -> None:
    for table in TABLES:
        op.execute(f"drop table {table}")
    op.execute("drop function protect_passage()")
