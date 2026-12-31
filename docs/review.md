# How a change is proved and reviewed

1. **Tests.** A requirement's test is named in its spec, such as T-BRN-01. The code marks the test that proves it. "All checks" fails if a finished task has no passing test that names it, or if any spec test in the task's text has not passed. The one exception is a check that only a person or a real device can make. That is recorded in [other proof](proofs/other-proof.md), and the table shows it as not tested.
2. **Proof table.** Each pull request gets a comment that lists what it names, the test for it, and the result.
3. **Evidence page.** Each pull request gets one HTML file with pictures of the running app on a phone and a desktop, logs from that run, the proof table and every test by name. GitHub makes it from files the same run produced, links it under the proof table, and keeps it for 90 days. The link needs a GitHub sign-in. For updates by Dependabot, which get no comment, it is on the run's page. The check fails if there is no picture, no log, or anything on the page did not pass. A new screen is added to `web/evidence/screens.mjs` in the pull request that builds it.
4. **Independent review.** Before a merge, a separate AI reviewer reads the specs and the change. It does not see the author's reasoning, and it tries to prove each problem by running it. Its findings go on the pull request, with what was done about each one.
5. **A person decides.** Nothing marked "must fix" is left open at a merge. Manav approves every merge.

The reviewer is also an AI, so it can miss things. It lowers the chance that the author and the tests share one misreading; it does not remove it.
