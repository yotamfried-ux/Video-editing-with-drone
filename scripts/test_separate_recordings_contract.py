#!/usr/bin/env python3
"""Rides recorded at different times are not repeats, and a ride already running when the camera starts is not short.

Two losses seen in one real run over catalogued footage:
1. final QA called three rides of one surfer "the exact same wave from another angle"; a repeat finding removes rides
   from the reel. It is now ignored when the clips' recording clocks rule a repeat out, and only then;
2. a 5.2 s ride filmed from the first frame was reported as 0.5-5.2 s and dropped for being shorter than 5 s.
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def check(ok: bool, msg: str) -> None:
    if not ok:
        raise SystemExit(f"separate recordings contract FAILED: {msg}")


def fact(index: int, source: str, start: float, end: float, at: float) -> dict:
    return {"clip_index": index, "source": source, "draft_start": at, "draft_end": at + end - start,
            "source_start": start, "source_end": end, "recording_end": None, "lead_in_sec": None,
            "reaches_recording_end": False}


def main() -> int:
    from pipeline import source_evidence_runner as runner
    from pipeline.event_length import action_length
    from pipeline.raw_timestamp_recovery import recover_event_timestamp
    from pipeline.stages.selector_candidates import build_selector_candidate_events

    repeat = {"type": "DUPLICATE_MOMENT", "severity": "critical", "at_seconds": 9, "note": "same wave, other angle"}
    blurry = {"type": "SOFT_FOCUS", "severity": "critical", "at_seconds": 9}
    first, later = "DJI_20260720161110_0104_D.MP4", "DJI_20260720161439_0112_D.MP4"

    apart = [fact(1, first, 0, 8, 0), fact(2, later, 0, 8, 8)]
    out = runner.reclassify_separate_recordings([repeat, blurry], apart)
    check([d["type"] for d in out] == [runner.DUPLICATE_REFUTED_TYPE, "SOFT_FOCUS"], f"minutes apart: {out}")
    check(out[0]["severity"] == "info" and out[0]["original_type"] == "DUPLICATE_MOMENT", "keeps what QA reported")
    check("recorded at a different time" in runner._clip_facts_prompt(apart), "the reviewer is told the fact")
    from pipeline import qa_gate_policy
    check(not qa_gate_policy.critical_defects({"defects": out[:1]}), "the note does not block")

    believed = {
        "two cameras running together": [fact(1, first, 0, 8, 0), fact(2, "DJI_20260720161112_0001_D.MP4", 0, 8, 8)],
        "overlapping windows of one file": [fact(1, first, 0, 8, 0), fact(2, first, 5, 12, 8)],
        "a file without a recording time": [fact(1, first, 0, 8, 0), fact(2, "clip.mp4", 0, 8, 8)],
        "an impossible recording time": [fact(1, first, 0, 8, 0), fact(2, "DJI_20261399999999_0001_D.MP4", 0, 8, 8)],
    }
    for case, facts in believed.items():
        check(runner.reclassify_separate_recordings([repeat], facts) == [repeat], f"{case}: the finding must stand")
        check("recorded at a different time" not in runner._clip_facts_prompt(facts), f"{case}: nothing to tell")
    windows = [fact(1, first, 0, 8, 0), fact(2, first, 8, 14, 8)]
    check(runner.reclassify_separate_recordings([repeat], windows) != [repeat], "consecutive parts of one file never repeat")

    check(action_length(0.5, 5.2) == 5.2 and action_length(1.0, 5.2) == 5.2, "a running action counts from the opening")
    check(round(action_length(1.5, 5.2), 2) == 3.7, "an action that starts later is measured from its start")
    person = {"id": "person_A", "events": [{"start": 0.5, "end": 5.2, "score": 8}, {"start": 7.0, "end": 10.0, "score": 8}]}
    rows = build_selector_candidate_events([person], source_video="x.mp4", min_event_sec=5.0)
    rows = rows.get("candidate_events") or rows.get("candidates") or rows.get("events") or []
    kept = {row["source_window"]["start"]: row["selected"] for row in rows}
    check(kept == {0.5: True, 7.0: False}, f"only the genuinely short moment is dropped: {kept}")
    recovered = recover_event_timestamp({"start": 0.5, "end": 5.2}, 5.0)
    check(recovered.get("timestamp_recovered") is False, "seconds are not re-read as minutes for a ride that is long enough")
    print("separate recordings contract ok")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
