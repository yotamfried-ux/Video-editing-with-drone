# Preregistration: EXP-17-003 — the 24 originals through the whole site, second attempt

- **Date:** 2027-01-01. Written before the run.
- **What runs:** the same as EXP-17-002 (`site-full-run.yml`, 24 originals, cold start, no catalogue where the pipeline
  runs).
- **Budget:** hard cap $1.80 ($0.60 reserved for later stages), inside the owner-authorised $10.00. Known spending so far is
  about $6.8.
- **Changed since EXP-17-002:** three things, listed with their causes in RESULT-EXP-17-002.
  1. The test unlocks the operator console again before the review.
  2. Measured evidence settles the analyzer's doubt about who the subject is.
  3. Close-ups of an athlete who was followed long before the reported start look for an earlier beginning. Probe
     53148005928: 0094's second ride opened at 16.2-16.7 s in 3 of 3 (catalogue 16.9 s, before 27.0 s). With the first 6 s
     kept from it, the look found an earlier start in 15 of 16 first rides and left alone the one that was still paddling.

## Pass criteria
1. Every step of `e2e/full-run.cjs` passes.
2. Against GT-v1: every catalogued ride is in a reel, and no reel joins two athletes' rides.
3. 0155 is in no reel, and the other rides of its athlete are in one reel.
4. Every published reel (no question asked) is correct.
5. Every correct reel that is withheld can be released by the operator's answer.

## Differences expected before the run
The end of 0094's first ride (which also makes its reel count as mixed), 0095 and the end of 0108 differ between the
recordings and the catalogue (RESULT-EXP-17-001). They count as failures here until the owner decides about them.
