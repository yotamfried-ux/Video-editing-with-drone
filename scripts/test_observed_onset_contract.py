#!/usr/bin/env python3
"""Contract: the start of an action moves only earlier, and only over frames where the athlete was seen to be in it.

Real cases: rides that ran from the first recorded frame were reported as starting at 1.5-3.5 s (0146, 0203, 0224),
while 0205 waits on the board before the wave and must not open there.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from pipeline import complete_action_window_policy as policy  # noqa: E402
from pipeline import observed_onset as onset  # noqa: E402
from pipeline import output_qualification as qualification  # noqa: E402
from pipeline import quality_preserving_framing as framing  # noqa: E402


def seen(start: float, before: list[str], after: str = "action", *, wrong_person: bool = False) -> dict | None:
    times = onset.sample_times(start, 6.0)
    lead = [t for t in times if t < start]
    assert len(before) == len(lead), (times, before)
    states = before + [after] * (len(times) - len(lead))
    answer = [(state, None if state == "not_visible" else (0.5, 0.4)) for state in states]
    tracked = [None] * (len(times) - 1) + [(0.9 if wrong_person else 0.51, 0.41)]
    return onset.conclude(times, answer, start, tracked)


def cut(start: float, refinement: dict | None, **event) -> dict:
    base = {"first_track_sec": start + 1.0, "last_track_sec": 10.0, "status": "unchanged"}
    return policy.normalize_complete_action_event(
        {"start": start, "end": 10.0, "window_refinement": {**base, **(refinement or {})}, **event})


def test_samples_reach_the_first_frame_and_never_past_the_longest_build_up() -> None:
    assert onset.sample_times(1.2, 6.0) == [0.0, 0.2, 0.7, 1.2, 1.7, 2.2]
    assert onset.sample_times(20.0, 2.0) == [18.0, 18.5, 19.0, 19.5, 20.0, 20.5, 21.0]
    # 0224: first detected at 7.3 s, so every frame up to there is asked about.
    assert onset.sample_times(1.5, 6.0, known_from=7.34)[-1] >= 7.34
    assert len(onset.sample_times(6.0, 6.0, known_from=60.0)) <= onset.MAX_FRAMES + 1


def test_a_ride_running_since_the_first_frame_opens_there() -> None:
    evidence = seen(1.5, ["buildup", "action", "action"])
    assert (evidence["observed_running_from_sec"], evidence["observed_before"]) == (0.0, None)
    assert evidence["observed_points"][0] == [0.0, 0.5, 0.4]
    event = cut(1.5, evidence)
    assert event["start"] == 0.0
    event.update(final_cut_start=0.0, final_cut_end=10.0)
    assert "lead_before_verified_actor" not in qualification.action_interval(event)["issues"]
    assert cut(event["start"], evidence, start_before_observed=1.5)["start"] == 0.0


def test_waiting_is_not_part_of_the_action_and_no_other_rule_adds_it() -> None:
    evidence = seen(1.5, ["waiting", "waiting", "buildup"])
    assert (evidence["observed_running_from_sec"], evidence["observed_before"]) == (1.0, "waiting")
    assert evidence["observed_points"][0][0] == 1.0, "where the athlete waited is not followed"
    lead_in = {"setup_first_track_sec": 0.0, "track_continuous_from_sec": 0.0}
    assert cut(1.5, {**lead_in, **evidence}, setup_start=0.0)["start"] == 1.0
    assert cut(1.5, lead_in, setup_start=0.0)["start"] == 0.0, "without the observation the old rule applies"


def test_nothing_moves_without_a_usable_observation() -> None:
    assert seen(1.5, ["action"] * 3, after="not_visible") is None, "the athlete was not recognised at the start"
    assert seen(1.5, ["action"] * 3, wrong_person=True) is None, "the model looked at somebody else (0201)"
    times = [0.0, 0.5, 1.0]
    row = lambda t, s: {"t": t, "state": s, "point": [400, 500]}  # noqa: E731
    good = [row(t, "action") for t in times]
    assert onset.parse(json.dumps({"frames": good}), times) == [("action", (0.5, 0.4))] * 3
    for bad in (good[:2], [*good[:2], row(1.5, "action")], [*good[:2], row(1.0, "surfing")],
                [*good[:2], {**good[2], "point": [400, 5000]}], [*good[:2], {**good[2], "point": [400]}]):
        assert onset.parse(json.dumps({"frames": bad}), times) is None
    assert onset.parse("no", times) is None

    event = {"start": 2.0, "end": 9.0, "target_track_id": "1", "window_refinement": {"status": "unchanged"}}
    original = onset.observe
    try:
        onset.observe = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("model unavailable"))
        assert onset.add_to_event(event, "a.mp4", []) == event
    finally:
        onset.observe = original
    assert onset.add_to_event(event, "missing.mp4", []) == event


def test_a_start_trimmed_to_the_first_detection_is_given_back() -> None:
    # 0229: reported at 0.8 s, first detected at 4.6 s, so the cut had moved to 4.07 s.
    event = cut(4.07, {"observed_running_from_sec": 0.0, "reasons": ["athlete_not_in_frame_at_start"]}, llm_start=0.8)
    assert event["start"] == 0.0


def test_the_crop_follows_the_athlete_from_where_they_were_seen() -> None:
    sample = {"frame_width": 1920.0, "frame_height": 1080.0, "confidence": 0.8, "visible_ratio": 1.0,
              "x1": 0.75, "x2": 0.85, "y1": 0.45, "y2": 0.55, "center_x": 0.8, "center_y": 0.5}
    tracked = [{**sample, "time_sec": 7.0 + i / 4} for i in range(12)]
    assert framing.build_follow_path(tracked, 0.0, 10.0, 1.2) is None, "7 s without a position: no guess, full frame"
    points = [[i / 2, 0.2 + 0.6 * i / 14, 0.5] for i in range(14)]
    path, inside = framing.build_follow_path(framing._with_observed_points(tracked, points, 0.0, 10.0), 0.0, 10.0, 1.2)
    assert path[0][1] < 0.2 * 1920 < path[0][1] + 507, "the athlete is in the first frame of the crop"
    assert inside >= framing.FOLLOW_MIN_INSIDE_RATIO
    assert framing._with_observed_points(tracked, None, 0.0, 10.0) == tracked


def test_a_long_untracked_lead_is_left_to_the_observation() -> None:
    from pipeline.action_validity_runtime import _observable_window
    found = [{"tracker_id": "1", "time_sec": 7.0 + i / 10, "xyxy": (10, 10, 20, 30)} for i in range(31)]
    assert _observable_window(0.0, 10.0, found, "1", 2.0) == (0.0, 10.0)
    assert _observable_window(0.0, 10.0, found, "1", 2.0, 0.0) == (7.0, 10.0)
    assert _observable_window(0.0, 10.0, found, "1", 2.0, 3.0) == (0.0, 10.0), "not recognised from the start of the clip"


def test_the_end_is_given_back_only_as_far_as_the_action_was_seen() -> None:
    """0203: reported until 15.0 s, tracked until 12.35 s, so the window was cut at 13.35 s in the middle of the ride."""
    times = onset.tail_times(13.35, 15.0)
    assert times[0] <= 12.35 and times[-1] <= 15.0
    known = [(0.5, 0.5) if t <= 12.4 else None for t in times]
    def tail(states: list[str], place: float = 0.5):
        return onset.conclude_tail(times, [(s, (place, 0.5) if s != "not_visible" else None) for s in states], 13.35, known)
    going = tail(["action"] * len(times))
    assert going["observed_running_until_sec"] == times[-1]
    assert tail(["action"] * 6 + ["waiting"] * (len(times) - 6))["observed_running_until_sec"] == times[5] > 13.35
    assert tail(["action"] * 3 + ["waiting"] * (len(times) - 3)) is None, "over before the cut: nothing moves"
    assert tail(["action"] * 3 + ["not_visible"] + ["action"] * (len(times) - 4)) is None, "a hole ends the run"
    assert tail(["action"] * len(times), place=0.8) is None, "somebody else"
    event = {"type": "surf_ride", "sport": "surfing", "start": 3.0, "end": 13.35, "llm_end": 15.0, "target_track_id": "1",
             "window_refinement": {"reasons": ["track_lost_before_end"], "first_track_sec": 3.0, "last_track_sec": 12.35,
                                   "observed_running_until_sec": times[-1]}}
    kept = policy.extend_to_observed_end(event, 20.0)
    assert kept["end"] == times[-1] and policy.extend_to_observed_end(kept, 20.0) == kept
    assert policy.extend_to_observed_end(event, 14.0)["end"] == 14.0, "never past the recording"
    issues = qualification.action_interval({**kept, "final_cut_start": 3.0, "final_cut_end": kept["end"]})["issues"]
    assert "tail_beyond_verified_actor" not in issues
    assert onset.observe_tail({**event, "window_refinement": {"reasons": []}}, __file__, []) is None, "no conflict, no question"


if __name__ == "__main__":
    for name, test in sorted(globals().items()):
        if name.startswith("test_"):
            test()
            print("ok ", name)
