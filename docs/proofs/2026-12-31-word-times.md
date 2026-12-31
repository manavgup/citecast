# Word times, and whether an aligner is needed

M1.4 left one check open: word times inside a phrase. The first proof run found 93% of 580 samples within 150 ms, against a speech recogniser that is itself only accurate to about 80 ms, and marked the result **not settled**. It also wrote that a separate aligner was probably not needed. The hand check of times inside phrases was not done. M4.5 is that check, and an aligner only if the check showed a need.

This measurement used the Kokoro adapter now on `main`, with the model's own sound lengths and the 75 ms correction from proof A. Each line was finished the way a stored render is finished, so the times are those of the file the player receives.

| | |
| --- | --- |
| Date | 2026-12-31 |
| Engine | Kokoro 1.0, lengths from the model, Misaki 0.9.4 |
| Voices | `af_heart` and `am_michael` |
| Lines | 40 lines from the speech suite, each said in both voices: 80 files, 800 spoken words, 564 script words |
| Reference | Forced alignment with torchaudio's MMS model, run only for this measurement and not kept in the product |

A sample counts as inside 150 ms when the start stored for that word is within 150 ms of the start given by forced alignment.

| Sample | Within 150 ms | Median error | 95th percentile |
| --- | --- | --- | --- |
| Spoken words, all | 790 of 800 (98.8%) | 34 ms | 99 ms |
| Spoken words, first in the line | 77 of 80 (96.2%) | 41 ms | 140 ms |
| Spoken words, inside a phrase | 713 of 720 (99.0%) | 32 ms | 97 ms |
| Script words, all | 561 of 564 (99.5%) | 35 ms | 96 ms |
| Script words, inside a phrase | 484 of 484 (100%) | 33 ms | 94 ms |

The 150 ms rule asks for 95%. Every row above meets it. The ten spoken words that missed were letter names such as the "I" in `CI/CD` and the "S" in `U.S.`, and the opening of `RBC's`, each between 151 ms and 175 ms. Script words join those letters into one time, which is why the script-word rows are the ones the player uses.

**No aligner is needed.** Kokoro's own word times meet the 150 ms rule, including inside a phrase. ES-03 still says to run a local aligner when a provider gives no word times. Kokoro gives them.

`test_kokoro_word_times_meet_the_150_ms_rule` checks, on every pull request, that every word has a time in order and that a word after a pause starts within 150 ms of the sound.

## Limits

- Forced alignment is a model, not a person listening. A hand check of a few spectrograms agreed with it: the stored starts fell on the changes in the sound.
- Playback speed is a player matter. The times are in the audio's own clock, so 0.75x, 1.5x and 2x keep the same offsets. The highlight at those speeds is T-PLY-02, with the transcript screen.
- Only two of the offered voices were measured.
