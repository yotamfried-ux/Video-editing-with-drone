# Result: EXP-16-003 (`q16-full-03`, Actions run 51219306383, commit `2c17db6c`)

**Verdict: NOT PASSED. Criterion 2 failed again: two rendered reels mix athletes.** Every wrong reel was withheld. For the
first time every catalogued ride is covered in full. Model cost: $0.99.

| Criterion | Result |
|---|---|
| 1. Exit code 0, 24 of 24 sources analysed | PASS |
| 2. No mixed reel, no footage without a ride | **FAIL**: 2 mixed reels, 2 windows that are not a catalogued ride, 3 reels with footage the catalogue excludes. All withheld; none was published |
| 3. Every ride in a reel or with a recorded reason | PASS: 24 of 24 in a reel |
| 4. Every reel decodes to specification | Not evaluated separately here |
| 5. R2 production state identical | PASS |

| Against the frozen GT-v1 | 16-001 | 16-002 | 16-003 |
|---|---|---|---|
| Rides found | 23 of 24 | 24 | 24 |
| Rides covered in full | 18 | 19 | **24** |
| Ride seconds missing | | 11.2 | **0** |
| Reels published, all correct | 8 of 8 | 8 of 8 | 5 of 5 |
| Mixed reels, all withheld | 1 | 2 | 2 |
| Correct reels withheld | | 2 | 3 |

**What was expected before the run**
- At least three of the five late rides open within 1 s of the label: met, all five open exactly on it.
- 0160 opens at 2.0 s (label 2.1 s): correct. The athlete was seen waiting before that.
- 0140 opens at 0.0 s and its label starts at 1.8 s: **this counts against the start check**. The measures above only count
  missing time, so they do not show it.

**What holds the rest back**
- Fewer reels were published than before because more videos were joined into one athlete's reel (12 reels, not 14). Six
  reels wait for the operator to confirm that the joined videos show one athlete. Both mixed reels are among them, and so
  are two of the three correct withheld ones (the third has a gap in its tracking). Clothing alone does not settle this automatically.
- One reel of several waves was 91.9 s long and failed QA for being over 90 s, against the owner's rule of one reel per
  athlete whatever its length. Fixed after this run.
- One run is not proof: the model reports slightly different times each time.

The end check and the sport of each recording (`d0ac663b`) came after this run and are not measured by it.
