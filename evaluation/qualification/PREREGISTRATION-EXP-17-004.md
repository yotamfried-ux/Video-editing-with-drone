# Preregistration: EXP-17-004 — the 24 originals through the whole site, third attempt

- **Date:** 2027-01-01. Written before the run.
- **What runs:** the same as EXP-17-003 (`site-full-run.yml`, 24 originals, cold start, no catalogue where the pipeline
  runs).
- **Budget:** hard cap $1.80 ($0.60 reserved for later stages), inside the owner-authorised $10.00. Known spending so far is
  about $8.05, so this is the last full run that fits.
- **Changed since EXP-17-003:** three things, with their causes in RESULT-EXP-17-003.
  1. When two people were equally likely to be the athlete, the other one is looked at too. Probe 53161725346 on 0126: the two
     other candidates were clearly not riding in 6 of 6 looks, the chosen one rode in 3 of 3.
  2. A named sleeve length counts, whatever the garment is called.
  3. The site test also releases the reels that ask a question, with a yes. This proves that the answer works. It says
     nothing about what the right answer is.

## Pass criteria
1. Every step of `e2e/full-run.cjs` passes.
2. Against GT-v1: every catalogued ride is in a reel, and no reel joins two athletes' rides.
3. 0155 is in no reel, and the other rides of its athlete are in one reel.
4. Every published reel (no question asked) is correct.
5. Every correct reel that is withheld is released by the operator's answer.
6. No athlete is split over several reels.

## Differences expected before the run
The same as before: the end of 0094's first ride (which also makes its reel count as mixed and its athletes as split), 0095,
and the end of 0108. They count as failures here until the owner decides about them.
