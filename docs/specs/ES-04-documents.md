# ES-04: Documents

| | |
| --- | --- |
| Status | Draft: approved when the pull request that adds it is merged |
| Version | 0.3, 2026-12-31. 0.3: a bad newer file is shown beside the version in use. 0.2: a call for the text of one page |
| Requirement prefix | DOC |
| Phase | 2 |
| Depends on | ES-02 for the form of a citation. Tables are in the [data model](data-model.md) |
| Used by | ES-05 Grounding, ES-06 Episodes, ES-10 Live questions |

## 1. Purpose

Take a person's own files, read their text, and say honestly what could not be read. Everything later rests on this text: a claim, a line and an answer each point to an exact place in it.

### Not covered

- Links to web pages and internal systems (M10.4)
- Reading text inside pictures and scans. The reader says that it could not read them
- Sharing a collection, and the list of many collections (M10.2). The first release shows one, "My documents" (D5)
- Permanent deletion of scripts and backups (ES-08)

## 2. Requirements

| ID | Requirement |
| --- | --- |
| DOC-001 | A person can add PDF, Word, PowerPoint, Markdown and text files, one or more at a time, by picker or by drag and drop. |
| DOC-002 | Every file ends as ready, part read or not added. A file that is not added has a reason in plain words, and nothing is made from it. |
| DOC-003 | A part-read document lists every page or slide with something missing. It can be used only after its owner confirms that list. |
| DOC-004 | Text keeps its reading order, page or slide number, and heading. Word and PowerPoint tables and speaker notes are read. |
| DOC-005 | Contents pages, page headers and footers, reference lists and repeated text are kept but marked, and do not count as usable words. |
| DOC-006 | The stored text of a document version never changes. A new file makes a new version. |
| DOC-007 | An episode is pinned to exact versions. A newer version changes no episode, and marks it "Source updated". |
| DOC-008 | Search finds passages by keyword, and also by meaning when a search model is set. It looks only in the document versions it is given. |
| DOC-009 | A document can be seen by its owner, and by a person who can open an episode that uses it. To anyone else it does not exist. The right is checked on every request. |
| DOC-010 | Deleting a document first shows the podcasts that use it. Deleting it withdraws those podcasts, and removes the file, its text and its claims. |
| DOC-011 | A citation opens the source text at its page, with the exact quote marked. |
| DOC-012 | Reading a file sends nothing outside this system, and a harmful file cannot stop other work. |

## 3. Adding a file

1. The browser sends one request for each file: `POST /collections/{id}/documents`. The body is the file. The header `X-File-Name` holds its name, percent-encoded. A name can be private, so it is never in an address.
2. The server decides the kind from the content, not only from the name. It refuses a kind it cannot read, an empty file, more than 50 MB, or more than 1,000 pages.
3. It stores the file, adds a `document_version` in state `reading`, and queues `read_document`. The answer is `202`.
4. If this owner already has the same bytes, the same document is returned, and is added to the collection. It is not read twice.

A person's documents live in a collection. The first visit to Studio makes one, "My documents".

## 4. Reading

| Kind | Read with | Page | Known limits |
| --- | --- | --- | --- |
| PDF | pypdf | Page number | Table columns can be lost. Text in pictures is not read |
| Word | python-docx | None: Word files do not store page numbers. Show the heading | Text boxes and drawings are not read |
| PowerPoint | python-pptx | Slide number. Speaker notes are passages of kind `notes` | Text in pictures and charts is not read |
| Markdown, text | Our own code | None. Show the heading | Must be UTF-8, or Windows-1252 |

These three libraries have open licences, are small and use no graphics card. They replace Docling from the product spec (D33). The reader is one function, `read(kind, bytes) -> Pages`, so another can take its place.

**Passages.** Join the lines of a paragraph and mend words that were split by a hyphen at a line end. Cut at headings and pages, then between paragraphs, then between sentences. A passage has at most 200 words and never crosses a page.

**Tables.** A Word or PowerPoint table is kept as one line for each row, with its column titles: `Region: West; Target: 40%`. A PDF passage with three or more lines of mostly numbers gets the kind `table`. The reviewer sees a warning on every line that rests on it, because a number may sit under the wrong title.

**Text that is not used.** Set `left_out` and keep the passage:

| Mark | Rule |
| --- | --- |
| `repeated` | The same line is at the top or bottom of at least half the pages, and of at least three. Or the same paragraph is already in this document |
| `contents` | A page where most lines end in a page number |
| `references` | After a heading such as "References", "Bibliography" or "Works cited", to the next heading of the same level |

Usable words are the words of all other passages. Text repeated across documents is counted once for each podcast (ES-06).

## 5. States

| State | Shown as | Meaning | Can be used |
| --- | --- | --- | --- |
| `reading` | Reading | Queued or being read | No |
| `ready` | Ready | All of it was read | Yes |
| `part_read` | Part read | Some pages have nothing we could read | After the owner confirms |
| `not_added` | Not added | Nothing could be used | No |

A page is missing if it has fewer than 5 words and holds a picture, or if reading it failed. A blank page is not missing.

| Problem | What the person reads |
| --- | --- |
| `picture_only` | "Page 4 is a picture. We cannot read text in pictures yet." |
| `no_text` | "This looks like a scan, so there is no text to read." |
| `damaged` | "This file is damaged and could not be opened." |
| `password` | "This file needs a password. Save a copy without one and add it again." |
| `unknown_kind` | "We can read PDF, Word, PowerPoint, Markdown and text files." |
| `too_large` | "This file is over 50 MB or 1,000 pages." |
| `too_little` | "This file has almost no text." Fewer than 20 usable words |
| `took_too_long` | "Reading took too long. Try a smaller file." |

## 6. Versions

"Replace with a newer file" adds version 2 to the same document. New podcasts use the newest version that can be used. An episode pinned to version 1 stays as it is and shows "Source updated". Its owner may make a new version of the episode (ES-07).

## 7. Search

`find(versions, text, most) -> [passage, score]`. It never takes a collection, so a caller must name exact versions.

1. **Keyword.** PostgreSQL text search. Any word of the question may match, and rarer matches rank higher.
2. **Meaning.** If `EMBEDDING_PROVIDER` is set, compare the question's vector with those stored on the passages. This is done in our code, over the pinned documents only. The product spec's pgvector is not needed at this size, and is missing on some machines (D34). Vectors from another model are ignored.
3. **Merge.** Add `1 / (60 + rank)` from each list, and sort.

With no search model, search is by keyword only. The Studio says so: "Search uses exact words. No search model is set."

## 8. Interface

| Call | Purpose |
| --- | --- |
| `GET /collections`, `GET /collections/{id}` | Collections, and one with its documents, states, problems, pages and usable words. Each has its newest version that can be used, and in `newer` a later one that cannot |
| `POST /collections/{id}/documents` | Add a file (section 3) |
| `POST /documents/{id}/versions` | Add a newer file |
| `POST /document-versions/{id}/confirm` | "Use it without these pages" |
| `GET /documents/{id}/uses` | The podcasts that use it, with their status |
| `DELETE /documents/{id}?withdraw=true` | Delete. Without `withdraw`, `409 in_use` if a podcast uses it |
| `POST /collections/{id}/search` | `{"text": "..."}`. The text is in the body, because an address can end up in a log |
| `GET /document-versions/{id}/text?part=2` | One page of the text that was read. A file without pages comes in parts of 10 passages |
| `GET /quotes/{id}` | The page's passages, the range to mark, document name, version, page, date, and a short-lived address of the original |

Someone else's ID returns `404 not_found`.

The player's `passages` (ES-02 section 8) stays, with a quote ID as its key: `heading`, `text`, `page`, `source`, and a new `mark: [first, past]`.

## 9. Privacy and safety

- Files and text stay in our database and file store. Text leaves only for the model that is configured (ES-05 section 8).
- Logs hold IDs, kinds, sizes and times. They never hold a file name, text or a search.
- The original is served with `nosniff`. Only a PDF opens in the browser; every other kind is downloaded.
- A file is unpacked with limits: 500 MB in all, and 5,000 parts. Links to outside files are not followed, and macros are never run.
- Reading has a limit of 5 minutes. A reader that crashes or hangs ends that job only, and the file is `not_added`.
- Deleting removes the stored file too, unless another document has the same content. The script of a withdrawn episode stays in the database, closed to everyone, until ES-08 defines permanent deletion. The delete dialog says this.

## 10. Screens

Studio is a second link in the top bar, beside "Episodes". The style is that of the present player: cards, tags and one main button.

**Documents (`/studio`)**

| State | What the person sees | What they can do |
| --- | --- | --- |
| Empty (B12) | "Add your first document." The kinds and the size limit. Which model is set, and the host name that text will be sent to | "Choose files", or drop files anywhere on the card |
| Sending | One row for each file, with a bar | Cancel |
| Reading | Row with a "Reading" tag. The list updates by itself | Leave the page; reading goes on |
| Ready | Name, pages, usable words, green "Ready" | "Show text", "Replace", "Delete" |
| Part read (C3) | Amber "Part read", and "3 of 24 slides could not be read" | "See what is missing" opens the list. "Use it without them" confirms |
| Not added | Red "Not added", and the reason from section 5 | "Remove", "Try another file" |
| At least one usable | As above | Main button: "Make a podcast" |
| Service down | "Your documents could not load." | "Try again" |

**Delete.** A dialog: "2 podcasts use this document. They will be withdrawn, and nobody can play them." Buttons: "Delete and withdraw", "Keep". With no podcasts: "Delete this document and its text?"

**Source viewer (B4).** On a desktop it is the panel beside the transcript. On a phone it covers the screen. It shows the document name, version, page or heading, and the text of that page with the quote marked in colour and with a line at its side. The page scrolls to the mark. Buttons: "Previous page", "Next page", "Open the original" (a PDF opens at that page), "Close". It shows the text that was read, not a picture of the page. The audio keeps playing (PLY-019). If the document was deleted: "This source has been removed."

## 11. Tests

"Automatic" tests run on every pull request with files that the tests make themselves.

| Test | Covers | Method |
| --- | --- | --- |
| T-DOC-01 | 001, 002 | Automatic. Add each kind, two at once, and the same file twice. A wrong name, an empty file and one that is too large are refused with the right reason |
| T-DOC-02 | 004 | Automatic. One known file of each kind, with headings, a table and speaker notes. Every sentence is found once, in order, with its slide or page |
| T-DOC-03 | 002, 003 | Automatic. A scan, a half-scanned file, a damaged file and one with a password. States, reasons and page lists are exact. An unconfirmed part-read document is refused for a podcast |
| T-DOC-04 | 005 | Automatic. A file with contents, headers, footers, references and repeated text. Usable words equal a count made by hand |
| T-DOC-05 | 006, 007 | Automatic. Replace a document that a published episode uses. The episode, its citations and its text are unchanged, and it is marked |
| T-DOC-06 | 008 | Automatic. 30 questions with known passages, on public or made-up documents. The passage is in the first 8 for at least 27, by keyword alone. A passage from a version that was not named is never returned |
| T-DOC-07 | 008 | Real search model. The same 30 questions, reworded with no shared words. Record how many are found, with and without the model |
| T-DOC-08 | 009 | Automatic. Another person calls every address with known IDs and gets 404. After an episode is shared they can open its sources, and after sharing ends they cannot |
| T-DOC-09 | 010 | Automatic. Delete a document used by two episodes. Both are withdrawn, and its file, passages, quotes and claims are gone. A file shared with another document stays |
| T-DOC-10 | 011 | Automatic. For 50 quotes, the marked text equals the quote exactly, also over a line break and typographic quotation marks |
| T-DOC-11 | 012 | Automatic. A file that unpacks to too much, one that refers to an outside file, and a reader that hangs. No outside call is made, and the next file is read |
| T-DOC-12 | 001, 002, 003, 011 | Automatic, in a browser at 390 and 1280 pixels wide. Every state in section 10 |
| T-DOC-13 | 002, 004 | Person. Read five real documents and compare the text with the pages. Record what was missed |

## 12. Open points

| Point | Default until decided |
| --- | --- |
| Reading scans | Not read. A local reader for pictures can be added behind the same function |
| Size limits | 50 MB and 1,000 pages |
| How long to keep an original | Until its owner deletes it. Review in ES-08 |
| Whether a listener of a shared podcast may open whole documents | Yes, because answers use all of them. The owner is told when sharing (ES-07) |
