# Result: EXP-16-001 (`q16-full-01`, Actions run 51159277495, commit `805c2a3d`)

**Verdict: NOT PASSED. Criterion 2 failed.** The run itself was complete and stable. Model cost: about $0.63 (154 calls).

| Criterion | Result |
|---|---|
| 1. Exit code 0, 24 of 24 sources analysed | PASS: exit code 0, 24 perception sidecars |
| 2. No mixed reel, no footage without a ride | **FAIL**: 1 mixed reel (0094) and 1 reel with a window that is not a catalogued ride (0095). QA withheld both; neither was published |
| 3. Every ride in a reel or with a recorded reason | PASS: 23 of 24 in a reel; 0152 has the reason `fragment_shorter_than_min_event_sec` |
| 4. Every reel decodes to specification | Not evaluated separately here |
| 5. R2 production state identical | PASS |

Scorecard against the frozen GT-v1: 18 of 24 rides covered in full; 14 reels, 8 published, all 8 correct; 3 correct reels withheld.

**What is behind the misses**
- Five rides start 1.5-3.4 s late (0074, 0094, 0115, 0142, 0146). In each the analyzer's own start was 3.5-6.8 s.
- 0152 was lost: the analyzer reported 4.5 s of a 7.9 s ride and the minimum event length dropped it.
- 0094 and 0095 are the two sources whose catalogue entries were already questioned. The frozen labels were not changed.

The fixes from the internet set (`evaluation/internet_surf_1`) came after this commit and are not measured by this run.
