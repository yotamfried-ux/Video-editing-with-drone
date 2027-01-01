# Result: EXP-17-001 — what the original recordings show about the errors of EXP-16-003

Run 53131164778 (`action-validity-experiment.yml`), 2027-01-01. Read-only, text results
only. Model cost: $0.79 of a $0.80 cap. The cap was reached near the end: three rides have no description, one has no stance
timeline, and no pair check was made (every pair reads REVIEW because nothing was asked). Nothing is concluded from those.

## Lookalikes (0143 and 0152)
Each ride was described alone, twice, in fixed terms. Five of the answers were unreadable.
- Sleeves: short twice in 0143, long twice in 0152. In the other reels with several rides, sleeves never differed
  between two rides of one athlete.
- Hair length (0118 against 0142, 0146, 0094) and the front foot (0108, 0094, 0115, 0143, 0152) did differ for one athlete
  or one ride. They are not used.
- Implemented as `pipeline/identity_looks.split_lookalikes`: a difference counts only when two looks at each ride confirm it.
- Limit: the rule was chosen on this pair. Only other footage can show how well it separates other lookalikes.

## Rides against the catalogue
- 0155: not a ride in all four looks ("popping up", then in the water). Now left out before athletes are matched.
- 0094, man: standing in every sample from about 5 to 21 s in all four looks. The catalogue ends his ride at 13.2 s.
- 0095: standing for about 6 s in all four looks. The catalogue excludes it as "no meaningful action".
- 0108: still standing in every sample up to the last frame (9.2 s). The catalogue excludes 6.8-9.2 s as "missing landing".

The last three are not fixed in code: a rule that reproduces the labels would contradict what the recordings show and the
written policy that active surfing counts. They need the owner's decision. The labels were not changed.
