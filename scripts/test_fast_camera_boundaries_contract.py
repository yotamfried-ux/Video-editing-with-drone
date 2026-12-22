#!/usr/bin/env python3
"""Contracts from the first independent internet set (fast follow camera, small riders, recordings cut mid-ride)."""
from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

from pipeline.chunk_timeline_runtime import build_chunk_specs, normalize_chunk_window  # noqa: E402
from pipeline.window_refinement import refine_event_window  # noqa: E402


def dets(track, t0, t1, x=500.0, step=0.1):
    n = int(round((t1 - t0) / step)) + 1
    return [SimpleNamespace(tracker_id=track, time_sec=round(t0 + i * step, 3), xyxy=(x, 400.0, x + 40, 500.0),
                            class_name="person", frame_width=1920, frame_height=1080) for i in range(n)]


def event(**extra):
    return {"start": 0.0, "end": 12.0, "target_track_id": "7", "timing_precise": True,
            "timing_evidence": "start 0.0s: standing on the wave; end 12.0s: rides into the foam", **extra}


def test_boundaries_follow_the_analyzer_when_the_track_was_only_renamed() -> None:
    late = dets("7", 2.4, 12.0)
    assert refine_event_window(event(), late)["start"] == 1.9, "nobody at the start: the trim must stay"
    renamed = refine_event_window(event(), late + dets("1", 0.0, 1.6))
    assert renamed["start"] == 0.0 and renamed["window_refinement"]["start_kept_for_track"] == "1", renamed
    # Same person under both ids at once (duplicate boxes) is still the same body.
    assert refine_event_window(event(), late + dets("1", 0.0, 4.0, x=505.0))["start"] == 0.0
    # Somebody else: seen at the same moment as the target in another place.
    assert refine_event_window(event(), late + dets("1", 0.0, 4.0, x=1200.0))["start"] == 1.9
    # Too long a hole between the two ids: nobody could be followed in it.
    assert refine_event_window(event(), late + dets("1", 0.0, 1.0))["start"] == 1.9
    # A person who only appears long after the claimed start says nothing about the start.
    assert refine_event_window(event(), late + dets("1", 1.2, 2.0))["start"] == 1.9
    # A default boundary without evidence is not an observation.
    assert refine_event_window(event(timing_evidence="", timing_precise=False), late + dets("1", 0.0, 1.6))["start"] == 1.9


def test_crop_and_qualification_follow_the_same_person() -> None:
    from pipeline import output_qualification, quality_preserving_framing as framing
    from pipeline.perception import runtime
    all_dets = dets("7", 2.4, 12.0) + dets("1", 0.0, 1.6, x=300.0)
    for d in all_dets:
        d.confidence, d.visible_ratio = 0.9, 1.0
    refined = {**refine_event_window(event(), all_dets), "track_id": "7"}
    original, runtime.load_sidecar_detections = runtime.load_sidecar_detections, lambda _p: all_dets
    try:
        samples = framing._track_trajectory("x.mp4", refined)
    finally:
        runtime.load_sidecar_detections = original
    assert min(s["time_sec"] for s in samples) == 0.0 and len(samples) == len(all_dets), len(samples)
    path = framing.build_follow_path(samples, 0.0, 12.0, 1.0)
    assert path is not None and path[1] >= 0.9, path
    interval = output_qualification.action_interval(refined)
    assert interval["issues"] == [] and "start_followed_across_track_id_change" in interval["notes"], interval


def test_end_follows_the_same_rule() -> None:
    early = dets("7", 0.0, 8.0)
    assert refine_event_window(event(), early)["end"] == 9.0
    assert refine_event_window(event(), early + dets("9", 8.6, 12.0))["end"] == 12.0
    assert refine_event_window(event(), early + dets("9", 6.0, 12.0, x=1200.0))["end"] == 9.0


def test_sparse_track_never_trims_one_side() -> None:
    sparse = dets("7", 5.0, 8.0) + dets("9", 11.8, 12.0)   # 3 s of track in a 12 s ride, a new id at its end
    refined = refine_event_window(event(), sparse)
    assert (refined["start"], refined["end"]) == (0.0, 12.0), refined


def test_ride_cut_by_the_recording_is_kept() -> None:
    spec = build_chunk_specs(5.421, 480.0, 1)[0]
    kept = normalize_chunk_window(1.5, 5.2, spec)
    assert kept["valid"] and kept["source_start"] == 1.32 and kept["source_end"] == 5.42, kept
    assert kept["recording_edge_widened"] is True
    head = normalize_chunk_window(0.0, 3.4, build_chunk_specs(20.0, 480.0, 1)[0])
    assert head["valid"] and (head["source_start"], head["source_end"]) == (0.0, 4.1), head
    long = build_chunk_specs(20.0, 480.0, 1)[0]
    assert not normalize_chunk_window(8.0, 11.5, long)["valid"], "a short event in mid-recording stays out"
    assert not normalize_chunk_window(18.0, 20.0, long)["valid"], "under 2.5 s is not a ride"
    first = build_chunk_specs(900.0, 480.0, 2)[0]
    assert not normalize_chunk_window(476.5, 479.9, first)["valid"], "the end of a chunk is not the end of the recording"


def test_short_rides_are_measured_on_what_the_cut_shows() -> None:
    from pipeline.event_length import is_fragment
    from pipeline.raw_timestamp_recovery import recover_event_timestamp
    from pipeline.stages.selector_candidates import build_selector_candidate_events
    assert is_fragment(5.5, 10.0, 5.0), "4.5 s without a reported build-up stays out"
    assert not is_fragment(5.5, 10.0, 5.0, setup_start=3.5), "its paddle-in belongs to the clip"
    assert is_fragment(5.5, 7.5, 5.0, setup_start=0.0), "a 2 s ripple stays out, however long the wait before it"
    assert not is_fragment(1.5, 5.2, 5.0, source_duration=5.42), "the recording ended mid-ride"
    assert is_fragment(1.5, 5.2, 5.0, source_duration=60.0), "the same length in mid-recording"
    assert is_fragment(3.6, 5.2, 5.0, source_duration=5.42), "under 2.5 s is not a ride"
    # Compact MM.SS answers are still recovered (7.05-7.39 is 34 s, not a 0.34 s fragment).
    fixed = recover_event_timestamp({"start": 7.05, "end": 7.39}, 5.0, max_duration_sec=480.0)
    assert (fixed["start"], fixed["end"]) == (425.0, 459.0), fixed
    rows = build_selector_candidate_events(
        [{"id": "a", "events": [{"start": 5.5, "end": 10.0, "setup_start": 3.5, "score": 7}]}],
        source_video="x.mp4", min_event_sec=5.0)
    assert rows["candidates"][0]["selected"] is True, rows


def test_event_dropped_for_missing_track_has_a_recorded_reason() -> None:
    import build_athlete_coverage_report as coverage
    import build_selection_decision_audit as audit
    with tempfile.TemporaryDirectory() as tmp:
        (Path(tmp) / "event_funnel.jsonl").write_text(json.dumps({
            "stage": "event_without_track_evidence", "source": "a.mp4", "person_id": "person_A", "event_type": "wave_catch",
            "start": 34.0, "end": 40.8, "reason": "insufficient_track_evidence"}) + "\nnot json\n", encoding="utf-8")
        records = audit._funnel_records(Path(tmp) / "run.log")
    row = {"source_video": "a.mp4", "event_type": "wave_catch", "source_window": {"start": 34.0, "end": 40.8},
           "discarded": True, "discard_cause": "selected_by_selector_not_emitted_as_draft"}
    stage, reason, _ = audit._candidate_stage_and_reason(row, {}, records)
    assert (stage, reason) == ("required_perception_policy", "insufficient_track_evidence"), (stage, reason)
    assert coverage._no_output_reason([{**row, "discard_cause_detailed": reason}]) == ("target_not_trackable", True)
    other = {**row, "source_window": {"start": 3.0, "end": 9.0}}
    assert audit._candidate_stage_and_reason(other, {}, records)[1] == "selected_by_selector_not_emitted_as_draft"


def test_policy_records_the_dropped_event() -> None:
    source = (ROOT / "pipeline/required_perception_policy.py").read_text(encoding="utf-8")
    assert '_funnel.record("event_without_track_evidence"' in source


if __name__ == "__main__":
    os.chdir(ROOT)
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn(); print("PASS", name)
