# Result: EXP-16-002 (`q16-full-02`, Actions run 51180500974, commit `6064aa20`)

**Verdict: NOT PASSED. Criterion 2 failed again.** More rides were found and covered than in EXP-16-001, but one more
reel mixes athletes. Model cost: about $0.65.

| Criterion | Result |
|---|---|
| 1. Exit code 0, 24 of 24 sources analysed | PASS |
| 2. No mixed reel, no footage without a ride | **FAIL**: 2 mixed reels, 1 reel with a window that is not a catalogued ride (0095 again) and 1 with footage the catalogue excludes (0094 again). All four were withheld; none was published |
| 3. Every ride in a reel or with a recorded reason | PASS: 24 of 24 in a reel |
| 4. Every reel decodes to specification | Not evaluated separately here |
| 5. R2 production state identical | PASS |

| Against the frozen GT-v1 | EXP-16-001 | EXP-16-002 |
|---|---|---|
| Rides found | 23 of 24 | 24 of 24 |
| Rides covered in full | 18 | 19 |
| Reels published, all correct | 8 of 8 | 8 of 8 |
| Mixed reels, all withheld | 1 | 2 |
| Reels with excluded or non-ride footage, all withheld | 2 | 2 |

**What is behind the misses**
- Five rides start 1.2-3.5 s late.
- All six withheld reels wait for the operator to confirm that the joined clips show one athlete. That is the intended
  path when clothing alone cannot prove it: the mixed reels are caught there, and correct ones cost one tap.

The short-ride rule of commit `4e100ca6` came after this run and is not measured by it.
