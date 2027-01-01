# Result: EXP-17-002 — the 24 originals through the whole site

Run 53133787052 (`site-full-run.yml`), 2027-01-01. Cost $0.95 (208 calls) of a $1.80 cap. **Failed: criteria 1, 2, 4 and 5.**

| Criterion | Result |
| --- | --- |
| 1 every step passes | Failed. Sign-up, upload (24 videos, 6.9 GB) and the pipeline run (88 min) passed. The review step timed out, so approval, delivery and the visitor's view were not reached. |
| 2 every ride in a reel, no reel joins athletes | Failed. 23 of 24 rides, 22 with at least 95%, 21 complete. One reel counts as mixed (0094, below). |
| 3 0155 out, its athlete whole | Passed. |
| 4 every published reel correct | Failed. 8 of 9 (EXP-16-003: 5). |
| 5 withheld reels can be released | Not reached. |

## Causes
- **Review step:** the operator console locks itself an hour after it was opened, on purpose. The run took longer and the
  test did not unlock again. The product is unchanged; the test now unlocks as an operator would.
- **0126 missing:** the tracker followed the athlete in every frame and two looks saw the ride, but the analyzer hesitated
  about who the subject was, and that word alone took the ride out. Measured evidence now settles such a doubt. A reported
  switch, loss or occlusion still blocks.
- **0094, second ride opens 10 s late:** the analyzer named only its last third. The whole-frame start check called the
  seconds before it "waiting" because the riders were small and lay on the board. Close-ups of a long-followed athlete now
  look for the earlier beginning.
- **0094, "mixed" reel:** the man is seen riding until about 21 s, the catalogue ends him at 13.2 s, and the second ride
  starts at 16.9 s. This is a difference between recording and catalogue, see RESULT-EXP-17-001.
- **0095:** two surfers ride one wave side by side. Which of them is kept varies between runs. The catalogue has no
  meaningful ride there.
