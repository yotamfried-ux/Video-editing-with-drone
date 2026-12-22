# Preregistration: EXP-16-001 — full 24-source cold run of the current pipeline

- **Date:** 2026-12-22. Written before the run.
- **Run ID:** `q16-full-01`, batch `batch_2026-10-03T12-19-52_ttgvat95` (the 24 GT-v1 sources, original 4K).
- **Budget:** hard cap $3.50, of which $1.10 is reserved for identity, action validity and final QA.
- **Isolation:** own R2 namespace, own temporary PostgreSQL. The production database is not reached.
- **Cold:** no model cache, no earlier decisions, `evaluation/` removed before inference.
- **Scoring, afterwards and elsewhere:** `gt_scorecard.py` against the untouched `gtv1_frozen.json`.

## Pass criteria
1. The run ends with exit code 0 and analyses 24 of 24 sources.
2. No reel mixes two athletes, and no reel shows footage without a ride.
3. Every catalogued ride is in a reel, or has an explicit recorded reason.
4. Every rendered reel decodes in full: 2160x3840, 30 fps, no audio, at most 90 s.
5. R2 production state is identical before and after.

**What a pass does not show:** these sources were used in development. It proves reliability and quality on known
footage, not on new footage. That needs an independent holdout (`docs/production-readiness/HOLDOUT-H1-PLAN.md`).
