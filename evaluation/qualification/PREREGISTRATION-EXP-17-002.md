# Preregistration: EXP-17-002 — the 24 originals through the whole site

- **Date:** 2027-01-01. Written before the run.
- **What runs:** `site-full-run.yml`. The 24 originals of EXP-16 are uploaded in the browser, the released job image runs
  the pipeline started by the operator screen, and the reels that need no answer are approved, delivered and opened by a
  visitor. Cold start, no catalogue on the machine where the pipeline runs.
- **Budget:** hard cap $1.80 ($0.60 of it reserved for later stages), inside the owner-authorised $10.00. Known spending so
  far is about $5.5.
- **Changed since EXP-16-003:** failed take-offs are left out before matching; lookalikes are separated by blind
  descriptions; the operator can settle a short tracking gap.

## Pass criteria
1. Every step of `e2e/full-run.cjs` passes.
2. Against GT-v1: every catalogued ride is in a reel, and no reel joins two athletes' rides.
3. 0155 is in no reel, and the other rides of its athlete are in one reel.
4. Every published reel (no question asked) is correct.
5. Every correct reel that is withheld can be released by the operator's answer.

## Expected before the run
- 0094, 0095 and the end of 0108 will still differ from the catalogue (RESULT-EXP-17-001). They will be reported as
  differences, not explained away.
- The new descriptions must not split an athlete who was whole in EXP-16-003.
