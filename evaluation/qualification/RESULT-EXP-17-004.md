# Result: EXP-17-004 — the 24 originals through the whole site, third attempt

Run 53162225645 (`site-full-run.yml`), 2027-01-01. Cost $0.90 (174 calls) of a $1.80 cap. **Criteria 1, 3 (first half) and 5
passed. 2, 4 and 6 failed.**

| Criterion | Result |
| --- | --- |
| 1 every step passes | Passed: sign-up, upload (24 videos, 6.9 GB), pipeline (89 min), review, 14 reels approved, 4 released by a yes, and a visitor opening all 18 clips. |
| 2 every ride in a reel, no reel joins athletes | Half. All 24 rides are in a reel, 23 complete; 0163 opens 0.7 s late. One reel counts as mixed (0094). |
| 3 0155 out, its athlete whole | 0155 is out. Its athlete (9524) is in one reel, which also counts as mixed (0094). |
| 4 every published reel correct | 13 of 14. The other one is 0095, which the catalogue excludes. |
| 5 withheld reels can be released | Passed: 4 of 4, and 0126 is no longer blocked. |
| 6 no athlete split | **Failed.** One athlete's five rides (0104, 0112, 0126, 0131, 0140) came out as five reels, worse than the four of EXP-17-003. |

| | EXP-17-002 | EXP-17-003 | EXP-17-004 |
| --- | --- | --- | --- |
| Rides complete / 24 | 21 | 24 | 23 |
| Published, correct | 8 of 9 | 9 of 10 | 13 of 14 |
| Reels for the athlete with five rides | 1 (four rides found) | 4 | 5 |

More published reels is not better here: five of the 14 are one athlete's.

## Causes
- **The split athlete:** the fix after EXP-17-003 treated one wording. This time the analyzer wrote "dark wetsuit top" for
  0112 and "t-shirt" for others, and the rule on words split the group again. The clustering model, which sees the pictures,
  had put all the rides in one group. The fault is that words outrank pictures. Now a conflict that only the words state is
  looked up: claims about sleeves in the blind close-up description every ride gets anyway, others in the pair check.
  What stays open splits as before.
- **One ride takes a whole group apart:** a single pair that differs made singles of everybody. Now the fewest possible
  rides leave. On a tie all of them leave.
- **Repeated questions:** the passes asked about the same two pictures up to four times. Within one run they now get one answer.
- **0163:** one look called the first 0.7 s "waiting" although the athlete is measured moving with the wave from the first
  frame. For less than a second at the start of a recording the measured motion now counts. In all saved runs this moves only
  this ride.
- **0094, 0095 and the end of 0108:** unchanged, for the owner to decide.

## Probes after the fix (no full run yet)
- **Probe 4** (run 53176170584, $0.55): the production grouping on the real pictures, twice, from the groups the model had
  proposed. The five rides stayed together once (with 0095, unconfirmed, so the operator is asked); the other time 0112 and
  0140 left. The three forced pairs of different athletes (0074+0151, 0143+0152, 0162+0143) all came apart. But in one replay
  0143 and 0152, which the model itself had grouped, stayed together as a question to the operator. That is an error.
- **Probe 5** (run 53179300420, $0.12): the raw close-up descriptions of eight rides. All 28 readable answers had the right
  sleeves, without one contradiction. Two more were complete but came without their opening or closing brace, so they were
  read as "nothing seen". (The cap cut the last rides short: 0140 and 0143 have two answers, 0152 one.)
- **What follows:** unreadable answers fit both wrong outcomes of probe 4, which did not record its answers, so this is an
  inference. The API is now told to keep the answer JSON, a missing brace is added, and an unreadable answer is asked for
  again. A ride without a description goes to the pair check.
  **This last change is covered by tests only. It has not been run on the real pictures.**

Known spending is about $9.8 of the authorised $10.00, so neither another probe nor a full run fits. The next step is a fourth
full run, once the owner has authorised a budget for it.
