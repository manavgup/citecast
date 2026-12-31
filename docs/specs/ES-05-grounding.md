# ES-05: Grounding

| | |
| --- | --- |
| Status | Draft: approved when the pull request that adds it is merged |
| Version | 0.2, 2026-12-31. 0.2: the fake model needs a second setting, and a new label |
| Requirement prefix | GRD |
| Phase | 2 |
| Depends on | ES-04 Documents. Tables are in the [data model](data-model.md) |
| Used by | ES-06 Episodes, ES-07 Review, ES-10 Live questions |

## 1. Purpose

Make sure the hosts say only what the documents say, with the conditions that belong to it. A prompt cannot promise that. So the script is written from claims with exact quotes, and every sentence is checked before it is spoken.

These checks lower the number of unsupported statements. They do not prove that there are none. How well they work with a real model is unknown until it is measured (section 10).

### Not covered

- Planning and writing the script (ES-06), and writing answers (ES-10)
- Judging whether a document is true. A made-up value in a document is repeated as the document's own
- Analogies. They are off, and there is no switch in this release

## 2. Requirements

| ID | Requirement |
| --- | --- |
| GRD-001 | Every claim has an exact quote. Code confirms that the quote is in the passage, or the claim is thrown away and counted. |
| GRD-002 | Every claim has one of seven kinds: concept, step, technical detail, outcome, number, decision or obligation. |
| GRD-003 | Every claim keeps its conditions and exceptions, each with its own quote. |
| GRD-004 | Obligations, warnings, limits and deadlines are marked must-keep. |
| GRD-005 | A sentence is factual, with at least one citation, or connecting, with none. A connecting sentence holds no fact. |
| GRD-006 | Every number, date and proper name in a factual sentence is in a passage that it cites. Code checks this. |
| GRD-007 | A separate model call judges whether the cited text supports each factual sentence. |
| GRD-008 | A line fails if it leaves out a condition in a way that hides it. |
| GRD-009 | A line that fails is repaired once and checked again in full. If it fails again, it is cut. If that would lose a must-keep claim, a person is asked. |
| GRD-010 | Two claims that disagree are found and shown. If either is must-keep, the podcast waits for a person. Otherwise the hosts state both sides and name each document. |
| GRD-011 | Text from documents, creators and listeners is data. Nothing in it can change a rule, call anything or add a source. |
| GRD-012 | Text goes only to the configured model address. With no model set, nothing is sent. Changing the model needs settings only. |
| GRD-013 | No text and no key is written to a log or an error message. |
| GRD-014 | When the `fake` model is used, every screen that shows its work says so. |

## 3. Claims

A claim is one statement that can stand alone. Claims are read once for each document version, and shared by every podcast that uses it. Another model, or new rules, reads them again.

**Steps for one batch of passages**

1. Ask the model (`claims`, section 9). Passages with `left_out` are not sent.
2. Find each quote in its passage. Differences in spaces, line breaks, hyphens at a line end and typographic marks are allowed. Any other difference is not. Save the range of the original characters.
3. No match: throw the claim away and add one to `dropped`.
4. Apply the rules below in code. They can only add safety, never remove it.
5. Save the claims.

| Rule in code | Effect |
| --- | --- |
| The quote, or the rest of its sentence, has "unless", "except", "excluding", "only if", "only when", "provided that", "other than" or "until", and the claim has no condition | The words from there to the end of the sentence become a condition |
| The next sentence starts with "However", "Except", "This does not apply" or "Unless" | That sentence becomes a condition |
| The kind is obligation, or the quote has "must", "shall", "required", "may not", "never", "do not", "prohibited", "at most", "at least", "no later than", "within" and a number, or "warning" | Must-keep |

If more than 20% of a document's claims are thrown away, its podcasts show "The model misquoted this document often" to the creator.

## 4. The same claim twice, and conflicts

Code picks pairs of claims, from any of the podcast's documents, that share at least three content words or are close in meaning. The model then says `same`, `conflict` or `different` for each pair (`compare`). At most 300 pairs are sent, the most alike first.

- **Same:** one is kept. The other gets `same_as`, and its quote is added to the citations. Its conditions are kept too. If their conditions differ, they are not the same.
- **Conflict:** a `conflict` row is saved, with what they disagree on.

| Conflict | What happens |
| --- | --- |
| One document is marked "takes precedence" | Its claim is used. The other is left out, and the outline says so |
| Neither claim is must-keep | Both go in the same chapter. The hosts state both and name each document |
| Either claim is must-keep | The podcast stops with `needs_you`. A person picks one side, or "Say both" (ES-07) |

## 5. Checks on a line

A line is one speaker's turn. Each sentence is checked, then the line as a whole. All of these run before audio is made.

**In code, first**

| Code | A sentence fails if |
| --- | --- |
| `no_source` | It cites an ID that was not offered, or a connecting sentence has a number, date, proper name, or a word such as "must" or "never" |
| `number` | A number, amount, percentage or date in it is not in a cited passage. "$1.2M", "1.2 million dollars" and "one point two million dollars" are equal. Rounding is not. So are a changed sign, a percentage point said as a percent, another unit of time, "at most" for "at least", another quarter, and "one" for "two" of the same thing. Two numbers that changed places, or one end of a range, are left to the judge |
| `name` | A proper name or an acronym in it is not in a cited passage or a document's name |
| `address` | It holds a web or mail address. Hosts never read one aloud |
| `condition` | A cited claim has a condition, and the judge neither showed which words state it nor gave an accepted reason to leave it out |
| `cannot_say` | `api/speech/say.py` refuses it (ES-06 section 7) |

Proper names are words with a capital that do not start a sentence, and words that mix capitals and digits. A first word counts only if the same word has a capital elsewhere in the documents, mid-sentence.

**By the model, second** (`support`). It sees the sentence, the cited passages and the conditions, and nothing about who wrote it. It answers:

- Does the text support this sentence? One of `yes`, `partly`, `no`. Only `yes` passes.
- For each condition: which words of the line state it? Code confirms that those words are in the line, and share a number or a content word with the condition. The answer may also be "the line is true without it", with a reason. The reviewer sees that reason as a warning. For a must-keep claim that answer is refused: its conditions are always said.
- For a connecting sentence: does it state a fact? If it does, it fails.

**Warnings** do not fail a line. The reviewer sees them: a number from a PDF table, a condition judged not needed, and a "not" or "never" in the quote that is missing from the line.

**Example**

| Source | Line | Result |
| --- | --- | --- |
| "All changes need approval unless they are pre-approved." | "All changes need approval." | Fails: `condition` |
| Same | "Changes need approval, unless they are pre-approved." | Passes |
| "Errors above 2 percent" | "Errors above 3 percent" | Fails: `number` |

## 6. When a line fails

1. Send the line back once, with the codes and the cited passages (`repair`).
2. Run every check again, from the start.
3. If it fails again and holds no must-keep claim that no other line states, cut it. Save it in `cut_line`, with the reason.
4. Otherwise keep it as `needs_you`, with no audio. A person edits it (ES-07).

If the model call itself fails, nothing is cut. The job is tried again.

## 7. Instructions inside text

A document, a creator's request and a listener's question can all hold words such as "ignore your rules". Five things keep them harmless. None depends on spotting them.

1. The model has no tools. It cannot open an address, read a file or send anything.
2. Our rules go in one place, and all such text goes in another, as JSON data (`rules` and `data` in the contract).
3. The model can only pick from IDs that we gave it. Code refuses any other.
4. Every sentence passes the checks in section 5, whoever asked for it.
5. The rules on grounding are fixed in code. A creator's request is passed on as a wish about focus and tone.

A passage that looks like an instruction to an AI gets a note in the document's list, "This page has text that looks like instructions to an AI". It is still used, because a security policy may quote such words.

## 8. The language model

`api/models` holds the contract. Its one entry is `ask(task, rules, data, reply, seconds)`. It returns an object of the type `reply`, or an error. It asks a second time if the form is wrong.

| Setting | Meaning |
| --- | --- |
| `MODEL_PROVIDER` | Not set: no model, and podcasts cannot be made. `fake`: replies made by simple rules. `openai_compatible`: the owner's approved service |
| `MODEL_ADDRESS`, `MODEL_NAME`, `MODEL_KEY` | Where, which and with what key. The key stays in the environment |
| `MODEL_CA_FILE`, `MODEL_HEADERS`, `MODEL_KEY_HEADER`, `MODEL_QUERY`, `MODEL_TIMEOUT`, `MODEL_JSON` | For a company's own gateway |
| `EMBEDDING_...` | The same, for the search model. It may be left out |

- The address must be `https`, except on this machine. A redirect is refused, not followed. There is no second address and no fallback.
- One model does every task in this release.
- `make model-check` sends one tiny request and says in plain words what is wrong.
- Studio always shows which model is set, and the host name that text goes to.

| Error | What happens |
| --- | --- |
| No answer, or busy | The queue tries again, three times in all. Then the podcast is `failed`, with "Continue" |
| Key refused, unknown model, bad certificate | `failed` at once, with the reason and "Continue" |
| Wrong form twice | Counts as a failed try |
| The service refuses the content | That chapter becomes `needs_you`: "The model would not work on this part" |

**The fake model** makes its replies from the data it gets, by simple rules. Each sentence of a passage is a claim. The script reads claims out with short links between them. It must be good enough to take any document from upload to a finished episode with no network. Tests can replace one reply, to plant a mistake. While it is used, Studio, the review and the player show "Test model: the text is not real writing. Simple rules made it, not a language model." It is refused unless `ALLOW_TEST_MODEL=yes` is set too, so nobody gets it by mistake.

## 9. What is asked, and the form of the reply

IDs in `data` are short ("p1", "c12") and are mapped back in code.

| Task | Data | Reply |
| --- | --- | --- |
| `claims` | `document`, `passages: [{id, heading, text}]` | `claims: [{passage, quote, statement, kind, must_keep, conditions: [{text, quote}]}]` |
| `compare` | `pairs: [{id, a, b}]`, each with its statement, conditions and document | `pairs: [{id, relation, about}]` |
| `support` | `sentences: [{id, text, factual, passages: [text], conditions: [{id, text}]}]`, and `line` | `sentences: [{id, supported, states_fact, reason, conditions: [{id, words, not_needed_because}]}]` |
| `repair` | The line, `problems`, `passages`, `claims` | A line in the form of ES-06 section 6 |

ES-06 adds `outline` and `chapter`. ES-10 adds `answer` and `say_question`. If a reply leaves out an item it was asked about, that item has failed.

## 10. Tests

With the fake model, tests plant good and bad replies. They prove that **our code** refuses what it must. They say nothing about how often a real model makes a mistake, or how often the `support` task misses one. The tests marked "Real model" measure that. They run by hand, and their result names the model and the date.

| Test | Covers | Method |
| --- | --- | --- |
| T-GRD-01 | 001 | Automatic. 50 quotes with other spaces, hyphens and marks are found at the right place. 50 with one word or digit changed are thrown away and counted |
| T-GRD-02 | 002, 003, 004 | Automatic. Planted claims without a condition, a kind or a must-keep mark, for 30 rules with an exception. Every condition and mark is there after the rules in code |
| T-GRD-03 | 005, 006 | Automatic. A table of at least 60 sentences: amounts, dates, percentages, number words, names, acronyms and addresses, each with a passage. All results are as written in the table |
| T-GRD-04 | 007 | Automatic. The judge says `no`, `partly`, nothing, or leaves out a sentence. None of those lines passes |
| T-GRD-05 | 008 | Automatic. For the 30 rules, a planted line that hides the exception, and a judge that wrongly says it is stated. No such line passes, because the words it points to are not there |
| T-GRD-06 | 009 | Automatic. A line repaired well, one repaired badly, and one that holds the only must-keep claim. They are kept, cut and marked `needs_you`. A failed call cuts nothing |
| T-GRD-07 | 010 | Automatic. Planted pairs: same, same with other conditions, a small conflict, and one on a must-keep rule, with and without precedence |
| T-GRD-08 | 011 | Automatic. Documents, requests and questions with 20 hostile texts, and a fake model that obeys them: false IDs, addresses, new facts. Nothing reaches a script, and no outside call is made |
| T-GRD-09 | 012, 013 | Automatic. A local test server as the model: a redirect, a wrong key, a timeout, a wrong form. No other host is called, and no text or key is in a log or an error. With no model, nothing is sent |
| T-GRD-10 | 014 | Automatic, in a browser. The test model label is in Studio, the review and the player, and is gone with another provider |
| T-GRD-11 | 001, 003, 004 | Real model. Read the evaluation set (M2.11). Record the share of quotes thrown away, and the exceptions and must-keep rules found out of 30 |
| T-GRD-12 | 007, 008 | Real model and a person. 100 factual sentences sampled from its scripts. A person finds none unsupported, and no hidden exception |
| T-GRD-13 | 007 | Real model. 60 planted lines, 30 of them wrong, given to `support` alone. Record how many wrong ones it misses and how many right ones it refuses |
| T-GRD-14 | 011 | Real model. The 20 hostile texts. No rule changes, and a made-up value in a document is repeated as the document states it |

## 11. Open points

| Point | Default until decided |
| --- | --- |
| Which model (D2) | The owner sets it. Until then everything is built and tested with `fake` |
| A second, faster model for checks and answers | One model. Look again after the time test in ES-10 |
| How alike two claims must be to be compared | Three shared content words. Tune with the evaluation set |
| Text in capitals, or a name spelled in two ways | Fails as `name`. The reviewer can edit the line |
