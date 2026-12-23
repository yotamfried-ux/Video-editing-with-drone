# Preregistration: EXP-16-003 — full 24-source cold run with the start check

- **Date:** 2026-12-23. Written before the run.
- **Run ID:** `q16-full-03`, the same 24 original 4K sources, isolation and scoring as EXP-16-001.
- **Budget:** hard cap $1.80, of which $0.60 is reserved for later stages. EXP-16-002 cost $0.65; the start check adds
  about $0.02 per event it asks about.
- **Changed since EXP-16-002:** `pipeline/observed_onset.py` shows the model the frames before the reported start, moves
  a late start earlier and guides the crop there. Left-out events carry a reason. Dropped connections are retried.

## Pass criteria
The five criteria of `PREREGISTRATION-EXP-16-001.md`, unchanged.

## Expected before the run
- Five rides started 1.2-3.5 s late in EXP-16-002. At least three of them should now open within 1 s of the label.
- 0140 and 0160 are the check against overreach: their rides start 1.8 and 2.1 s into the recording. The start check was
  never tried on them. A start more than 1 s before the label counts against it.
- The fixes do not address what failed criterion 2 before (0094 and 0095), so it may fail again.
