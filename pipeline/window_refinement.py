"""Trim an event window to the footage where its tracked athlete is actually in frame.

The LLM names an event's start/end seconds; the perception sidecar knows, frame by frame, when the
athlete's track exists. Where the two disagree by more than the sampling gap — the athlete is not yet
in frame at `start`, or the track is gone well before `end` — the window is cut back to the tracked
span. It only ever shrinks a window, so a wrong or sparse sidecar can cost footage but never invents
any, and an event is left untouched when the trimmed result would be too short to publish.
"""
from __future__ import annotations

import os
from statistics import median
from typing import Any, Iterable

DEFAULT_LOST_TOLERANCE_SEC = 1.5
DEFAULT_PAD_START_SEC = 0.5
DEFAULT_PAD_END_SEC = 1.0
DEFAULT_MIN_WINDOW_SEC = 5.0
# A fall is where an athlete's track is expected to end: they go under the whitewater and the detector loses them.
# When the analyzer says the action ends in a fall, a track lost up to this long before that end is the fall
# itself, not a sign the window ran past the athlete. Run 43013005072, 0160: the analyzer ended the ride at 10.8 s
# "falls off the board into the water", the track was lost 2.1 s earlier, refinement cut to 9.7 s, and final QA
# rejected the reel: "the source shows the ride continuing and ending in a fall".
FALL_TRACK_LOSS_MAX_SEC = 2.5
_FALL_TERMS = (
    "falls", "fall ", "fell", "wipeout", "wipe out", "wipes out", "wiped out", "loses balance", "lost balance",
    "loses his balance", "loses her balance", "knocked off", "bails", "goes under",
)


def ends_in_fall(event: dict[str, Any]) -> bool:
    """True when the analyzer's own account of the action's end is a fall (wipeout), for any sport.

    Reads the part of `timing_evidence` that describes the end ("...; end 5.0s: athlete falls into the
    whitewater"); without timing evidence, the event description.
    """
    evidence = str(event.get("timing_evidence") or "").lower()
    if evidence:
        marker = evidence.rfind("end ")
        text = evidence[marker:] if marker >= 0 else evidence
    else:
        text = str(event.get("description") or "").lower()
    text = " " + text + " "
    return any(term in text for term in _FALL_TERMS)
MIN_TRACK_DETECTIONS = 3


def enabled() -> bool:
    return os.getenv("WINDOW_REFINE", "1").strip().lower() not in {"0", "false", "no", "off"}


def _num(value: Any, default: float | None = None) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _track_times(detections: Iterable[Any], track_id: str, lo: float, hi: float) -> list[float]:
    times = sorted(
        float(d.time_sec)
        for d in detections
        if d.tracker_id is not None and str(d.tracker_id) == track_id and lo <= float(d.time_sec) <= hi
    )
    return times


TRACK_CONTINUITY_GAP_SEC = 0.4   # a longer hole in a track may be another person under the same id


def continuous_presence_from(detections: Iterable[Any], track_id: str, anchor: float) -> float | None:
    """Earliest second from which the track is seen WITHOUT a hole longer than TRACK_CONTINUITY_GAP_SEC up to `anchor`.

    `first_track_sec` only looks one second before the analyzer's start, so it says nothing about how long the athlete
    has been in frame; this does (a run of dense detections walked backwards from the anchor). None when the track is
    not seen near the anchor at all.
    """
    times = _track_times(detections, track_id, 0.0, anchor + 1.0)
    near = [i for i, t in enumerate(times) if t >= anchor - 1.0]
    if not near:
        return None
    i = near[0]
    cont = times[i]
    while i > 0 and times[i] - times[i - 1] <= TRACK_CONTINUITY_GAP_SEC:
        i -= 1
        cont = times[i]
    return round(cont, 2)


def _sampling_gap(times: list[float]) -> float:
    gaps = [b - a for a, b in zip(times, times[1:]) if b > a]
    return median(gaps) if gaps else 0.0


def _largest_gap(times: list[float]) -> tuple[float, float | None]:
    """Longest stretch inside the track with no detection: (length, second it starts at)."""
    best, at = 0.0, None
    for a, b in zip(times, times[1:]):
        if b - a > best:
            best, at = b - a, a
    return round(best, 2), (round(at, 2) if at is not None else None)


UNATTRIBUTED_NEAR_BOUNDARY_SEC = 0.5   # how close to the analyzer's boundary the unattributed person must be seen
RENAME_MAX_GAP_SEC = 1.0               # longest hole between the two ids; the crop pans across it (action_onset uses the same)
SAME_BODY_CENTRE_HEIGHTS = 1.0         # box centres closer than this (in box heights) at one moment are one body


def _box_of(det: Any) -> tuple[float, float, float] | None:
    try:
        x1, y1, x2, y2 = (float(v) for v in det.xyxy)
    except (AttributeError, TypeError, ValueError):
        return None
    return (x1 + x2) / 2.0, (y1 + y2) / 2.0, max(1.0, y2 - y1)


def athlete_may_be_under_another_id(detections: Iterable[Any], track_id: str, boundary: float,
                                    target_edge: float) -> tuple[str, float, float] | None:
    """(track id, first seen, last seen) of a person at `boundary` who cannot be told apart from the target, or None.

    `target_edge` is where the target's own track starts (or ends) near that boundary; the other id must reach it
    within RENAME_MAX_GAP_SEC, otherwise the reel would open on seconds in which nobody is followed.

    A track that starts late does not prove the athlete was out of frame: with fast camera motion the tracker drops
    a rider and picks them up again under a new id. Somebody else is only proven by being seen at the same moment as
    the target in another place. A person at the boundary without that proof may be the target, so the analyzer's
    observed boundary stands (internet set internet-surf-1: 4 rides lost their first 1.2-2.3 s this way).
    """
    target: dict[float, tuple[float, float, float]] = {}
    others: dict[str, dict[float, tuple[float, float, float]]] = {}
    for det in detections:
        tid = getattr(det, "tracker_id", None)
        name = str(getattr(det, "class_name", None) or "person").lower()
        box = _box_of(det)
        if tid is None or box is None or name not in {"person", "athlete"}:
            continue
        moment = round(float(det.time_sec), 2)
        if str(tid) == track_id:
            target[moment] = box
        else:
            others.setdefault(str(tid), {})[moment] = box
    for tid, seen in sorted(others.items()):
        if not any(abs(t - boundary) <= UNATTRIBUTED_NEAR_BOUNDARY_SEC for t in seen):
            continue
        low, high = min(seen), max(seen)
        if not (low - RENAME_MAX_GAP_SEC <= target_edge <= high + RENAME_MAX_GAP_SEC):
            continue
        apart = False
        for moment in seen.keys() & target.keys():
            (ax, ay, ah), (bx, by, bh) = seen[moment], target[moment]
            if ((ax - bx) ** 2 + (ay - by) ** 2) ** 0.5 > SAME_BODY_CENTRE_HEIGHTS * max(ah, bh):
                apart = True
                break
        if not apart:
            return tid, round(low, 2), round(high, 2)
    return None


def _boundary_observed(event: dict[str, Any]) -> bool:
    """The analyzer said what is visible at the boundaries, so they are observations and not defaults."""
    return event.get("timing_precise") is True and bool(str(event.get("timing_evidence") or "").strip())


def refine_event_window(
    event: dict[str, Any],
    detections: list[Any],
    *,
    lost_tolerance: float = DEFAULT_LOST_TOLERANCE_SEC,
    pad_start: float = DEFAULT_PAD_START_SEC,
    pad_end: float = DEFAULT_PAD_END_SEC,
    min_window: float = DEFAULT_MIN_WINDOW_SEC,
) -> dict[str, Any]:
    """Return a copy of `event` with start/end cut to its target track's visible span."""
    track_id = event.get("target_track_id")
    start, end = _num(event.get("start")), _num(event.get("end"))
    if track_id is None or start is None or end is None or end <= start:
        return event
    # Look a little beyond the window so a track that is present right at an edge is not mistaken
    # for a missing one.
    times = _track_times(detections, str(track_id), start - 1.0, end + 1.0)
    if len(times) < MIN_TRACK_DETECTIONS:
        return event

    tolerance = max(lost_tolerance, 3.0 * _sampling_gap(times))
    first, last = times[0], times[-1]
    # Measured, not acted on: a track that vanishes for seconds and "returns" inside the window may be another
    # person picked up under the same id (run 42891165218, 0094: the window ran 9 s past the athlete's ride into
    # another surfer's). The trace prints this so the next run shows whether such gaps separate the two.
    gap, gap_at = _largest_gap(times)
    measured = {"max_track_gap_sec": gap, "max_track_gap_start_sec": gap_at}
    continuous_from = continuous_presence_from(detections, str(track_id), start)
    if continuous_from is not None:
        measured["track_continuous_from_sec"] = continuous_from
    # Where the athlete is first tracked between the analyzer's setup_start and start: the earliest second a cut
    # can open on them (pipeline.complete_action_window_policy.extend_to_setup). `first` cannot answer this, it
    # only looks 1 s before start.
    setup = _num(event.get("setup_start"))
    if setup is not None and setup < start:
        lead = _track_times(detections, str(track_id), max(0.0, setup - 0.5), start)
        if lead:
            measured["setup_first_track_sec"] = round(lead[0], 2)
        # FIX-PQ-11-001: motion-supported onset (Core), parameters from the event's sport profile.
        try:
            from pipeline.action_onset import motion_supported_onset
            from pipeline.sport_profiles import profile_for_event
            onset = motion_supported_onset(detections, track_id, start=start, setup=setup,
                                           policy=profile_for_event(event).onset)
        except Exception:                       # evidence, never a reason to fail the window
            onset = None
        if onset and onset["onset_sec"] < start - 0.05:
            measured["onset_motion_from_sec"] = onset["onset_sec"]
            measured["onset_motion_steps"] = onset["steps"]
    # EXP-14-001: the recording opens on the actor already paddling/riding (camera-motion compensated), so the cut may
    # start on the first recorded frame (complete_action_window_policy.extend_to_recording_start). Evidence only.
    try:
        from pipeline.action_onset import in_progress_from_recording_start
        from pipeline.sport_profiles import profile_for_event
        running = in_progress_from_recording_start(detections, track_id, start=start,
                                                   policy=profile_for_event(event).onset)
    except Exception:                           # evidence, never a reason to fail the window
        running = None
    if running:
        measured["in_progress_from_recording_start"] = True
        measured["in_progress_motion_steps"] = running["steps"]
    new_start, new_end = start, end
    reasons: list[str] = []
    observed = _boundary_observed(event)
    # A track seen for less than a publishable window is no measure of the ride: judged on the target's own span,
    # before either boundary is kept for another reason, so a kept end cannot turn a sparse track into a start trim.
    own_start = max(start, first - pad_start) if first - start > tolerance else start
    fell = end - last <= FALL_TRACK_LOSS_MAX_SEC and ends_in_fall(event)
    own_end = min(end, last + pad_end) if end - last > tolerance and not fell else end
    if own_end - own_start < min_window and (own_start, own_end) != (start, end):
        return {**event, "window_refinement": {"status": "skipped_too_short", "first_track_sec": round(first, 2), "last_track_sec": round(last, 2), **measured}}
    if first - start > tolerance:
        other = athlete_may_be_under_another_id(detections, str(track_id), start, first) if observed else None
        if other is not None:
            measured["start_kept_for_track"], measured["start_kept_from_sec"] = other[0], other[1]
        else:
            new_start = max(start, first - pad_start)
            reasons.append("athlete_not_in_frame_at_start")
    fall_kept = False
    if end - last > tolerance:
        if fell:
            fall_kept = True  # the athlete went under: the fall is the end of the action, keep it
        else:
            other = athlete_may_be_under_another_id(detections, str(track_id), end, last) if observed else None
            if other is not None:
                measured["end_kept_for_track"], measured["end_kept_until_sec"] = other[0], other[2]
            else:
                new_end = min(end, last + pad_end)
                reasons.append("track_lost_before_end")
    if fall_kept:
        measured = {**measured, "track_lost_in_fall_kept": True}
    if not reasons:
        return {**event, "window_refinement": {"status": "unchanged", "first_track_sec": round(first, 2), "last_track_sec": round(last, 2), **measured}}
    if new_end - new_start < min_window:
        return {**event, "window_refinement": {"status": "skipped_too_short", "first_track_sec": round(first, 2), "last_track_sec": round(last, 2), **measured}}

    refined = {
        **event,
        "start": round(new_start, 2),
        "end": round(new_end, 2),
        "llm_start": round(start, 2),
        "llm_end": round(end, 2),
        "window_refined": True,
    }
    # Phase times that point into the part just removed would make window_policy.resolve_window
    # stretch the window straight back out to them.
    clamped: dict[str, float] = {}
    setup = _num(event.get("setup_start"))
    if setup is not None and setup < new_start:
        refined["setup_start"] = None
        clamped["setup_start"] = setup
    outcome = _num(event.get("outcome_end"))
    if outcome is not None and outcome > new_end:
        refined["outcome_end"] = round(new_end, 2)
        clamped["outcome_end"] = outcome
    refined["window_refinement"] = {
        "status": "trimmed",
        "reasons": reasons,
        "first_track_sec": round(first, 2),
        "last_track_sec": round(last, 2),
        "start_shift": round(new_start - start, 2),
        "end_shift": round(new_end - end, 2),
        "clamped_phase_times": clamped,
        **measured,
    }
    return refined
