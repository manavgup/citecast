# Playback limits

PLY-018 asks that playback continue in a background tab, and on a locked phone where the browser allows it, and that known limits are written down.

## What this build does

- Each chapter's script is one file. The player leaves that file only to play an answer, then returns to the same place (ES-01 section 3.2, method A, decision D23).
- Two audio elements play in turn. A join starts the next file before the last one is paused.
- A hidden tab still hears `timeupdate` from the audio clock, so a split segment can stop even when timers are slowed.
- Play, pause and skip are offered on the lock screen through the Media Session API. Audio elements play inline, which iPhone Safari needs.

## Known limits

| Limit | Why |
| --- | --- |
| Locked iPhone, 10 minutes, across a split | Not run on a real phone in this change. M5.5 asks for that check before M6 starts. If it fails, ES-01 says to move to method C. |
| Ten listeners comparing joined and single-file audio (T-PLY-07) | Not run. The automated check measures gap, click and loudness of the chapter file against the segment files. |
| Hidden tab for 10 minutes | The automated check covers a hidden tab across one split, with timers slowed to once a second. A 10-minute run is M7.2. |
| Safari, Firefox, Edge, Android | Only Chromium on this machine has been used. |
| Browser may still stop sound | A phone call, a headset pause key, Low Power Mode, or a browser that blocks background audio can stop playback. The player then shows Play. |
| Autoplay | The browser may refuse to start sound until the listener taps Play. |

These limits stay until a person records the missing checks in [other proof](other-proof.md).
