# Decision log

Add new decisions at the end. To change one, add a new entry that names the old one.

## Approved

D1 to D24 were approved by Manav Gupta on 2026-12-30. Later entries are approved when he merges the pull request that adds them.

| ID | Decision | Reason |
| --- | --- | --- |
| D4 | Build from the current product spec, not the copy in the handoff bundle | The bundled copy lacked fixes already accepted |
| D5 | First release: one collection, two hosts, two personas | Proves the live question experience sooner |
| D6 | Every answer joins the listener's copy, with one-tap removal | Asking each time interrupts listening |
| D7 | Panels are a pilot trial; data and contracts allow one to four speakers now | Adding speakers later would touch every part |
| D8 | Outline, script and publication are approved separately; one person may give the last two in the prototype | Shows what the reviewer actually checked |
| D9 | The learning goal is required | An outline needs an outcome to aim at |
| D10 | Personas are named Engineering and Leadership, not Technical and Executive | One set of names in specs and screens |
| D11 | Navigation is Listen, Studio and Insights, shown by role | Learners do not see tools they cannot use |
| D12 | Engineering specs live in this repository; the product spec stays in its document | Avoids copies drifting apart |
| D13 | A late answer is saved where the question was asked, and offered rather than played | Two rules in the product spec conflicted |
| D14 | Playlist items cover whole sentences, not words | Every split falls between sentences, so words added nothing |
| D15 | When a listener asks during an answer, the rest of that answer plays while the follow-up is prepared | Keeps the agreed order and fills the wait |
| D16 | A spoken question appears as text only after the listener stops talking | Live text would need streaming recognition |
| D17 | A conflict between documents stops a podcast only if it affects a must-keep rule. Otherwise the hosts state both sides | A person should settle a rule; other differences can be explained |
| D18 | A partly read document may be used once the creator confirms what is missing | Blocking it would lose good text; using it silently would hide a gap |
| D19 | When a new version is published, listeners keep their copy and are offered the new one. Questions do not move across | Their answers were checked against the old version |
| D20 | Audio is made before script approval | The reviewer can listen, and an edit renders one line |
| D1 | The proofs run on Claude's cloud machine for now: 2 cores of an Intel Xeon at 2.30 GHz, 7 GB memory, no graphics card | Available at once. Speech speed must be measured again on the machine that will be used for real |
| D21 | `main` changes only through a pull request, with no exceptions for the owner | Every change leaves a record that can be reviewed |
| D22 | A host says the listener's question aloud before answering it. The host may paraphrase, with no word limit. This replaces the earlier rule that the question is only shown as text | A listener who is not looking at the screen knows what is being answered, live and on replay |
| D23 | The proofs are accepted on 2026-12-30 with some checks not run. Audio is joined with one file for each chapter | Live insertion works, and speech is accurate. The checks not run move into the build, listed in `specs/TASKS.md` |
| D24 | Every pull request shows a proof table and gets an independent AI review. A finished task needs a passing test, or a dated record if only a person or a real device can check it | Green checks prove only what the tests cover, and one author could misread a requirement in both code and tests |
| D25 | Every pull request has an evidence page with pictures of the app, logs and test results from its own run | Manav can see what changed without running it |
| D26 | The first real episode is made from RBC's public Q4 2026 strategic update (https://www.rbc.com/investor-relations/_assets-custom/pdf/2026q4strategicupdate.pdf). The PDF is linked, not copied into this repository | A real document, with charts, footnotes and forward-looking statements that the hosts must handle correctly |
| D27 | Follow-ups to one question play in the order they were asked, each followed by its own follow-ups. Where two chapters meet, the earlier chapter's question goes first, even if it was asked later | Changes ES-02 7.3, which put the earlier question first everywhere. That would let one chapter's answer play inside the next chapter |
| D28 | Kokoro runs inside the worker, with Misaki for pronunciation. This replaces the separate Kokoro-FastAPI service and eSpeak | One part fewer to run, word times from the model itself, no GPL code, and an unknown word stops a line instead of being guessed |
| D29 | The playlist comes with its words, word times, sources and questions in one answer | The spec gave the player no way to get the words. One request instead of one for each line |
| D30 | The demonstration episode is built early, on the real backend. Its script and answers are written ahead of time, and only wordings on the list are answered | Manav can judge the experience before the rest is built. A near match could answer the wrong question |
| D31 | An event says only that a copy has a new version. The player then loads the playlist, instead of applying the change itself | A lost or late event can never leave a wrong playlist, and there is one way to build it instead of two. A playlist is small |
| D42 | The app can also start without Docker, as `make start-local`. PostgreSQL comes from an npm package and ffmpeg from a Python package. Neither is part of Citecast or handed on by us | Manav's work laptop has no administrator rights and may have no Docker. D32 to D41 belong to the specs for M8 and M9 |

## Open

| ID | Question | Blocks |
| --- | --- | --- |
| D2 | Which language model may be used for scripts and answers? | Phase 2 |
| D3 | Who builds this, and who approves the first episode? | Dates; phase 2 review |
