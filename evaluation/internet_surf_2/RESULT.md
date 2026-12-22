# Result: internet-surf-2, first run on unseen clips

20 clips with 23 rides, labelled and locked before the run. Code: commit `4e100ca6`. Model cost: about $0.45.

**Verdict: NOT PASSED. Criterion 1 failed.**

| Criterion (locked before the run) | Result |
|---|---|
| 1. The run ends without an error, every clip and event has an outcome | **FAIL**: all 20 clips were processed, but the run ended with exit code 1 |
| 2. No wrong reel is published | PASS: 3 published, 3 correct |
| 3. At least 18 of 23 rides found | PASS: 19 found, 11 of them in full |

**Criterion 1.** Clip 0235 is 3.8 s long in total. Its ride was left out as too short for a reel and the reason was
recorded, but the final gate did not read that reason and reported a lost athlete. Fixed in `07f81d16`: a paid run of
0235 with 0223 and 0237 ($0.04) ended with exit code 0, two published reels and the reason recorded for 0235.

**Reels.** 15 were made: 3 published, 7 correct ones withheld, 4 with two athletes and 1 with a window without a ride.
The five wrong ones were all withheld.
- Four of the seven correct ones (0220, 0225, 0226, 0234) passed final QA and were stopped only because the tracker lost
  the athlete for part of the clip. From now on the operator can settle that question on the Review screen.
- The same screen would also offer three of the four mixed reels for that answer. There the operator is the safeguard.

**Rides not found:** 0221 (second ride), 0231, 0232 (first ride), 0235.

**Limits.** The clips are other shots from the same two source videos as internet-surf-1. Once this set has been used to
fix the pipeline it is no longer unseen.
