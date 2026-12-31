# ES-07: Review

| | |
| --- | --- |
| Status | Draft: approved when the pull request that adds it is merged |
| Version | 0.3, 2026-12-31. 0.3: the rest of a chapter names its lines. 0.2: an edit may cite a passage, and must still state its rules |
| Requirement prefix | REV |
| Phase | 2 |
| Depends on | ES-05 Grounding, ES-06 Episodes. Tables are in the [data model](data-model.md) |
| Used by | ES-10 Live questions |

## 1. Purpose

A person decides what is planned, what is said and who may hear it. The system shows them what to look at, and keeps a record of who approved what.

### Not covered

- Roles for a whole organization, and sign-in through it (ES-08)
- Comments and discussion between reviewers
- Turning a live answer into part of the episode (M10.10)

## 2. Requirements

| ID | Requirement |
| --- | --- |
| REV-001 | Outline, script and publication are approved separately. Each approval records who, when and exactly what was approved. |
| REV-002 | An approval counts only while what was approved is unchanged. |
| REV-003 | A person may give all three approvals for a podcast that only they can hear. It is labelled "Approved by the person who made it. Not expert-reviewed." |
| REV-004 | A podcast can be shared only after someone other than its owner has approved the script. |
| REV-005 | The reviewer sees every line with its source passage, its conditions, its warnings and its check result, and can hear it. |
| REV-006 | The reviewer can approve, edit or cut a line, or take a suggested one. |
| REV-007 | An edited line gets every check again. Only that line gets new audio and needs approval again. |
| REV-008 | A line that states the only copy of a must-keep claim cannot be cut. |
| REV-009 | An episode cannot be published with an unsupported, unchecked or silent line, or an open conflict on a must-keep rule. |
| REV-010 | A person settles a conflict between documents by choosing one side or both. The choice is recorded. |
| REV-011 | A published version never changes. A correction makes a new version, and lines that did not change keep their review. |
| REV-012 | The owner chooses who can hear an episode, and can withdraw it. Both work at once. |
| REV-013 | Until publication, only the owner and the reviewers can open an episode or its audio. |

## 3. Who approves (decision D3)

D3 is still open: nobody has been named to approve the first episodes. This spec takes a default that lets work go on (D38).

| | Only me | Shared |
| --- | --- | --- |
| Outline | The owner | The owner or a reviewer |
| Script | The owner | **A reviewer who is not the owner** |
| Publication | The owner | The owner or that reviewer |
| Label in the list and the player | "Approved by the person who made it. Not expert-reviewed." | "Reviewed by {name} on {date}" |

- The owner names a reviewer by their sign-in name.
- The label names a person. It never says "expert", because the system cannot know that.
- Before sharing, the owner reads: "These people will hear it, ask questions about it, and be able to read the documents behind it."
- An expert should review an episode before it is used as official training. The product spec says so, and no label here replaces that.

## 4. How an approval stays true

Each approval stores a hash of its content. It counts only while the hash of the present content is the same. So nothing has to be reset, and nothing can be forgotten.

| Approval | Hash of |
| --- | --- |
| Outline | Goal, persona, format, tone, request, length, document versions, and each chapter's title, order and claims |
| Script | The IDs of all lines, in order. A new line has a new ID |
| Publication | The script hash, and "only me" or "shared" |

A listener's change of voice is in none of them.

**The rules for giving one**

- **Outline:** no open conflict on a must-keep claim.
- **Script:** status `ready`, and this person has approved every factual line.
- **Publication:** both others count, and every chapter has its audio.

**Publishing** is one transaction. It locks the version, checks all of REV-009 and the three approvals again, saves the publication approval and sets `published_at`. The database also refuses to publish a version that has a `making` row and lacks one of the three kinds of approval.

## 5. Lines

| State | Meaning |
| --- | --- |
| Checked | Passed, and waits for a person |
| Look at this | Passed with a warning (ES-05 section 5) |
| Needs you | Failed twice, or cannot be said |
| Checking | Just edited |
| Approved | Approved by this reviewer |
| Cut | Taken out by a person or by the checks. Listed at the end of its chapter |

**Approve.** One line, or "Approve the rest of this chapter". The second leaves out lines marked "Look at this" and "Needs you", which must be opened one at a time.

**Edit.** The person changes the words of each sentence. Its sources stay, and they can pick another passage by search. An edit that no longer states the only copy of a must-keep claim fails with `must_keep`. Saving makes a new version of the line and queues `check_line`. The old version stays in place until the new one passes, so the episode is never silent. If the new one fails, the reason stands beside the text the person wrote, and they can go on editing.

**Suggestion.** If the checks found a wording that passes, "Use this wording" takes it. It still needs approval.

**Overrule.** The judge can be wrong. For the codes `support` and `name` a person may choose "The source does support this" and write why. The reason is stored and shown. The other codes cannot be overruled: a number, a missing source, a hidden condition or a web address must be fixed.

**Cut.** Refused with `must_keep` if the line has the only copy of a must-keep claim: "This line holds a rule that must stay. Edit it instead."

After an edit or a cut, only the chapter's joined file is made again.

## 6. Screens

**Outline (B1)**

| Part or state | What the person sees |
| --- | --- |
| Top | Goal, persona, format. "33 minutes, 5 chapters". If it was lowered: "The documents hold enough for 33 minutes, not 40" with "Add documents" |
| Chapter | A card: number, title, minutes, "How it serves your goal", and its claims with their documents, closed at first. A lock on must-keep claims. Buttons: "Rename", "Move up", "Move down", "Remove" |
| Coverage | For each document: headings, and "9 of 14 points used". Those not used are listed |
| Not supported | "Your request asks for costs. The documents give none." |
| Conflict open | A yellow card first: "Two documents disagree on a rule". "Approve" is off, and says why |
| Changed | "Save changes", "Undo" |
| Main buttons | "Approve and write the script", "Plan again" with a box for a note |

**Conflict (B14)**

Two cards side by side, one above the other on a phone. Each has the document, its version and date, the page, and the passage with the quote marked. Above them: what they disagree on. Buttons: "Use this one" on each, and "Say both". After the choice: "Settled by ana, 31 December". It can be changed until the outline is approved.

**Script**

| Part or state | What the person sees |
| --- | --- |
| Top | "41 of 86 lines approved". Filter: "All", "Needs you", "Look at this", "Not approved" |
| Line | Speaker, words, state, and a small play button. A connecting line says "Link, no facts" and needs no approval |
| Chosen line | On a desktop, a panel at the right. On a phone, below the line. The source with the quote marked, the conditions with the words that state each, warnings, and the buttons "Approve", "Edit", "Cut" |
| Needs you | The reason in plain words: "The source says 2 percent. The line says 3." The suggestion, if there is one |
| Editing (B14) | One text box for each sentence. Its sources below, with "Change source". "Save and check", "Cancel" |
| Checking | "Checking this line", then its new state |
| Failed again | The same reasons beside the text. "Save and check" again, "Cut", or "The source does support this" where that is allowed |
| Words | A list of words the voices do not know. For each: a box "Say it as", "Listen", "Save" |
| End | "Approve the script", off until every factual line is approved |

Keys: Down and Up move between lines, A approves, E edits. They do nothing while typing.

**Publication (B3)**

| Part or state | What the person sees |
| --- | --- |
| Who can hear it | "Only me", which is chosen at first, or "People I choose", with a box for names |
| Shared, no reviewer yet | "Someone else has to approve the script first." A box for the reviewer's name, and "Ask for a review" |
| Waiting | "Waiting for ben to review. 41 of 86 lines approved" |
| Before publishing | Title, minutes, documents, the label listeners will see, and any note, such as a length below the choice |
| Main button | "Publish" |
| Published | "Published as version 1." Buttons: "Listen", "Make a new version", "Withdraw" |
| Refused | What is missing, with a link to it |

**A shorter way for yourself.** On a script for "Only me" with no line marked "Needs you" or "Look at this", one button does it all: "Approve all and listen". It says: "You approve the script and publish it for yourself. Nobody else has checked it." The three approvals are still stored one by one.

**The reviewer** finds the podcast under "To review" in Studio. They can do everything on the script screen. They cannot change the outline or delete the podcast.

## 7. Versions

| Why | How |
| --- | --- |
| "Correct some lines" | A draft with the same documents, outline and lines. Reviews of the same lines are copied. Edit, approve, publish |
| "Use the newest documents" | A draft with the same choices and new document versions. It starts from the claims again |

Listeners keep their copy and are offered the new version (ES-02 7.1). A reviewer of a published episode can approve its lines, so that it can be shared. To change one they ask for a new version.

**Withdraw.** The episode leaves every list, and its addresses answer `404`. Audio addresses that were already given out stop within 15 minutes. "Publish again" takes the withdrawal back. An episode whose document was deleted cannot come back.

## 8. Interface

| Call | Purpose |
| --- | --- |
| `POST /episode-versions/{id}/approvals` | `{kind, hash}`, and `audience` for publication. `409 changed` if the hash is old, `409 not_allowed` with the reason |
| `GET /episode-versions/{id}/script` | Lines with state, sources, conditions, warnings, suggestion and audio, cut lines, and the present hashes |
| `POST /episode-versions/{id}/lines/{line}/approve`, `.../cut`, `.../overrule` | Section 5 |
| `PUT /episode-versions/{id}/lines/{line}` | `{sentences: [{text, citations}]}`. A citation is a quote ID, or the ID of a passage, which is then cited as a whole. Returns the new line's ID. `409 changed` if someone else edited it first |
| `POST /episode-versions/{id}/chapters/{number}/approve` | The rest of a chapter: `{lines}`, the IDs that were on the screen. `409 changed` if others wait now |
| `POST /conflicts/{id}` | `{settled: "a"}` |
| `PUT /episodes/{id}/people` | Names, each with the role reviewer or listener |
| `POST /episodes/{id}/versions` | `{why: "correct"}` or `{why: "documents"}` |
| `POST /episodes/{id}/withdraw`, `.../restore` | Section 7 |

`GET /episodes` and `POST /episode-versions/{id}/branch` (ES-02) must ask the same question first: is this a hand-written sample, or does this person own the episode or have a role in it, and is it published and not withdrawn? Every later call on a copy asks it again. To anyone else the answer is `404`.

## 9. Tests

| Test | Covers | Method |
| --- | --- | --- |
| T-REV-01 | 001, 002 | Automatic. Give each approval, then change each thing in section 4, one at a time. Exactly the right approvals stop counting. A listener's change of voice stops none |
| T-REV-02 | 003, 004 | Automatic. One person makes, approves and hears a private episode, with its label. Sharing it is refused until a second person has approved the script. The owner naming themselves as reviewer is refused |
| T-REV-03 | 005, 006 | Automatic. The script answer has every line with its source, conditions, warnings and result. Each action gives the state in section 5. "Approve the rest" leaves out marked lines |
| T-REV-04 | 007 | Automatic. Edit one line of 80. One line is voiced, one loses its approval, and the chapter file is made again. A failed edit leaves the old line playing |
| T-REV-05 | 006, 008, 009 | Automatic. Cutting the only must-keep line is refused. `number` cannot be overruled, and `support` can, with a reason |
| T-REV-06 | 009, 010 | Automatic. Try to publish with each kind of gap, through the calls and as the application's database role. All are refused. After the last gap is closed it works |
| T-REV-07 | 011 | Automatic. Publish version 1, correct one line, publish version 2. Version 1 and its listeners' copies are the same as before, and only one line had to be approved |
| T-REV-08 | 012, 013 | Automatic. A stranger, a listener and a reviewer call every address before publication, after it, after a role is taken away and after withdrawal. Each gets what section 8 says |
| T-REV-09 | 001, 003, 005, 006, 010 | Automatic, in a browser at 390 and 1280 pixels wide, by keyboard too. Every state in section 6 |
| T-REV-10 | 005 | Person. Someone who knows the subject reviews a real 10-minute script with 5 planted errors. Record how many they find and how long it takes |

## 10. Open points

| Point | Default until decided |
| --- | --- |
| Who approves the first episodes (D3) | Section 3 |
| May a reviewer edit a line and then approve it? | Yes. It has passed the checks again, and the record shows both |
| Putting back a line that was cut | Not in this release. The button asks first |
