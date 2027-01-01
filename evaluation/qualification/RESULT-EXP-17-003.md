# Result: EXP-17-003 — the 24 originals through the whole site, second attempt

Run 53149094365 (`site-full-run.yml`), 2027-01-01. Cost $0.86 (165 calls) of a $1.80 cap. **Criteria 1 and 3 passed. 2, 4 and
5 failed.**

| Criterion | Result |
| --- | --- |
| 1 every step passes | Passed: sign-up, upload (24 videos, 6.9 GB), pipeline (89 min), review, approval, 10 deliveries, and a visitor opening all 10 clips. |
| 2 every ride in a reel, no reel joins athletes | Half. All 24 rides are in a reel, each complete. One reel counts as mixed (0094, below). |
| 3 0155 out, its athlete whole | Passed. |
| 4 every published reel correct | 9 of 10. The tenth is 0095, a ride the catalogue excludes. |
| 5 withheld reels can be released | Failed: 0126 was blocked without a question, so no answer could release it. |

| | EXP-17-002 | EXP-17-003 |
| --- | --- | --- |
| Rides complete / 24 | 21 | 24 |
| Published, correct | 8 of 9 | 9 of 10 |

Not a criterion, but an error: one athlete's five rides (0104, 0112, 0126, 0131, 0140) came out as four reels. In EXP-17-002
the four of them that were found were in one reel.

## Causes
- **0126 blocked:** two people were about as close to the point the analyzer gave, so the tracker marked its choice as
  undecided. Replayed on the run's tracks, a small move of that point decides whether this happens. Two close-up looks then saw
  the chosen person ride, but the mark stayed. Now the other candidate is looked at as well. If that one clearly does not
  ride, the doubt is settled. Otherwise the reel stays blocked.
- **Five rides, four reels:** the analyzer wrote "short-sleeve rash guard" for 0104. The reader of these texts took every
  "rash guard" for long sleeves, which contradicts the "t-shirt" in 0140, and a contradiction splits the whole group. A named
  sleeve length now counts, and a rash guard alone names none.
- **0094 (mixed) and 0095:** the recordings and the catalogue disagree (RESULT-EXP-17-001). The catalogue ends the man's ride
  in 0094 at 13.2 s. He is seen standing until about 21 s, beside the second ride, which starts at 16.9 s. These are for the
  owner to decide. Nothing in the pipeline was fitted to them.
