"""Coverage-first per-athlete performance reel policy.

Every usable wave for one surfer belongs in that surfer's performance reel.
Scores control ordering and emphasis, not whether a readable ride disappears.
Whole rides are packed below the 90-second platform ceiling and split only
between rides. Another surfer may be present or active on the same wave when
the target surfer remains the clear, continuous center of the selected ride.
"""
from __future__ import annotations

import logging
import sys
from pathlib import Path
from typing import Any

from integrations import event_funnel as _funnel

logger = logging.getLogger(__name__)

MAX_PERFORMANCE_REEL_SEC = 89.0
RENDERED_TIMELINE_RESERVED_SECONDS = 2.75
# Cycle 11: these definitions live in the surfing profile (pipeline/sport_profiles/surfing.py); the names stay as
# read-only aliases for existing callers and contracts.
from pipeline.sport_profiles.surfing import SURFING as _SURFING_PROFILE  # noqa: E402
_SURF_TERMS = set(_SURFING_PROFILE.event_terms)
_FAILED_TAKEOFF_TERMS = set(_SURFING_PROFILE.failed_attempt_terms)
_HARD_REJECT_DEFECTS = {
    "DUPLICATE_MOMENT", "IDENTITY_MISMATCH", "NO_VISIBLE_ACTION",
}
_REPAIR_WITHOUT_DROP_DEFECTS = {
    "PREMATURE_CUT", "CUT_TOO_EARLY", "UNNATURAL_SLOWMO",
}
_INSTALLED_FLAG = "_sportreel_performance_reel_policy_installed"
_ORCHESTRATOR_FLAG = "_sportreel_performance_reel_post_installed"

_SURF_PROMPT_OVERRIDE = """

SURFING COVERAGE CONTRACT — THIS OVERRIDES THE GENERIC HIGHLIGHT COUNT AND
SCORE-CUTOFF RULES ABOVE WHEN THE FOOTAGE IS SURFING:
- Detect and return EVERY DISTINCT WAVE RIDE for each surfer, not only the best
  highlights and not an arbitrary 3-8 event sample.
- A lower score changes ordering and edit emphasis; it does NOT remove a completed
  readable ride from that surfer's performance reel.
- A surfer is the featured athlete of their own reel; the frame does not need to
  contain only that surfer. Another surfer may enter, cross, or ride the SAME WAVE.
  Keep the full ride when the target surfer remains the clear, continuous center and
  the selected maneuvers are attributable to that surfer.
- Exclude a wave only when there is explicit hard evidence that no usable ride was
  established, such as an immediate failed takeoff, no visible/readable surfing,
  a duplicate of the same physical wave, target loss, identity switch, or evidence
  that the selected action actually belongs to a different athlete.
- Do NOT use another visible/active surfer as a rejection reason by itself.
- Use one event for the complete ride: takeoff/setup through the natural finish,
  fall, kick-out, or loss of the wave. Do not split one wave into separate turns.
- Keep separate waves as separate events so the editor can pack all whole rides
  into consecutive reels of at most 90 seconds and split only between waves.
- In the JSON, set ride_completed=true for a completed readable ride. Set
  ride_completed=false only with hard_reject_reason explaining the explicit
  failed-takeoff/no-ride or target-identity evidence.
"""


class PerformanceReelPackingError(RuntimeError):
    """Raised when a complete ride cannot fit inside one platform-valid reel."""


def _text(event: dict[str, Any], activity: str = "") -> str:
    return " ".join(
        [
            activity,
            str(event.get("sport", "")),
            str(event.get("type", "")),
            str(event.get("description", "")),
            str(event.get("hard_reject_reason", "")),
        ]
    ).lower()


def coverage_profile(event: dict[str, Any], activity: str = ""):
    """The coverage-first sport profile this event belongs to, or None (Core: score policy only).

    Activity first, then the event's sport, then the profile vocabulary (pipeline.sport_profiles). A surf
    `ride_segment` always belongs to the surfing profile (legacy contract).
    """
    from pipeline.sport_profiles import GENERIC, all_profiles, profile_for_event
    if event.get("ride_segment"):
        return _SURFING_PROFILE
    profile = profile_for_event(event, activity)
    if profile is GENERIC or not profile.coverage_first:
        text = _text(event, activity)
        for candidate in all_profiles():
            if candidate.coverage_first and any(term in text for term in candidate.event_terms):
                return candidate
        return None
    text = _text(event, activity)
    return profile if any(term in text for term in profile.event_terms) else None


def is_surf_event(event: dict[str, Any], activity: str = "") -> bool:
    """Return whether an event belongs to the surfing coverage contract."""
    if event.get("ride_segment"):
        return True
    return any(term in _text(event, activity) for term in _SURF_TERMS)


def is_explicit_failed_takeoff(event: dict[str, Any], activity: str = "") -> bool:
    """Reject explicit no-ride evidence regardless of score (the matching profile's failed-attempt definition)."""
    profile = coverage_profile(event, activity) or _SURFING_PROFILE
    reason = str(event.get("hard_reject_reason") or "").strip().lower()
    if reason in profile.failed_attempt_reasons:
        return True
    return any(term in _text(event, activity) for term in profile.failed_attempt_terms)


ELIGIBLE, INELIGIBLE, UNCERTAIN = "ELIGIBLE", "INELIGIBLE", "UNCERTAIN"


def classify_event_eligibility(event: dict[str, Any], activity: str = "") -> dict[str, str]:
    """Why an event is or is not admitted, as a typed verdict instead of a bare boolean.

    ELIGIBLE: the analyzer itself rated it a highlight (score >= 6) and stated no failed takeoff.
    INELIGIBLE: an explicit no-ride statement, or a non-surf event below the score.
    UNCERTAIN: a surf event admitted only by the coverage rule, with no positive rating behind it.

    The verdict records what the admission rests on; it rests on the analyzer's words, not on an independent
    check of the footage (run 43725044948: 0095 and 0155 were rated 9 and 7 and described as real rides, and
    the human catalog excludes both).
    """
    profile = coverage_profile(event, activity)
    if profile is not None and is_explicit_failed_takeoff(event, activity):
        return {"verdict": INELIGIBLE, "basis": "explicit_no_ride_statement"}
    try:
        score = int(event.get("score", 0))
    except (TypeError, ValueError):
        score = 0
    if score >= 6:
        return {"verdict": ELIGIBLE, "basis": "analyzer_score"}
    if profile is not None:
        prefix = "surf" if profile.profile_id == "surfing" else profile.profile_id
        return {"verdict": UNCERTAIN, "basis": f"{prefix}_coverage_rule_without_positive_score"}
    return {"verdict": INELIGIBLE, "basis": "score_below_threshold"}


def keep_event_for_performance_reel(event: dict[str, Any], activity: str = "") -> bool:
    """Apply coverage-first admission while preserving non-surf score policy. Stamps the typed verdict."""
    eligibility = classify_event_eligibility(event, activity)
    if isinstance(event, dict):
        event["eligibility"] = eligibility
    return eligibility["verdict"] != INELIGIBLE




def _no_output_reason_for_person(person: dict[str, Any], activity: str) -> str:
    existing = str(person.get("no_output_reason") or "").strip()
    if existing:
        return existing
    events = [event for event in person.get("events", []) or [] if isinstance(event, dict)]
    if not events:
        return "no_complete_action"
    if all(is_explicit_failed_takeoff(event, activity) for event in events if is_surf_event(event, activity)):
        return "no_complete_action"
    if any(is_surf_event(event, activity) for event in events):
        return "explicit_hard_reject"
    return "quality_below_threshold"


# A tracked person whose track lasts this long, moves this far across the frame and is mostly outside every ride
# the analyzer returned is reported as a possible missed ride. Measurement only: nothing is added or removed.
_MISSED_RIDE_MIN_SPAN_SEC = 4.0
_MISSED_RIDE_MIN_TRAVEL_FRAMES = 0.25
_MISSED_RIDE_MAX_COVERED = 0.5


def _det_field(det: Any, name: str) -> Any:
    return det.get(name) if isinstance(det, dict) else getattr(det, name, None)


def missed_ride_candidates(people: list[dict[str, Any]], detections: list) -> list[dict[str, Any]]:
    """Tracked people the analyzer gave no ride to, as evidence for "does the analysis miss waves?".

    Run 42891165218: the analyzer listed 33 people with no event (`no_complete_action` 27) and none was reported
    by name. The catalog shows one of them rode a full wave (0094, a father and child, 19.8 s) and no reel had it.
    Returns, per long moving track outside every kept ride: track id, span, travel in frame widths, coverage.
    """
    windows: list[tuple[float, float]] = []
    for person in people:
        for event in person.get("events", []) or []:
            try:
                windows.append((float(event["start"]), float(event["end"])))
            except (KeyError, TypeError, ValueError):
                continue
    tracks: dict[Any, list[tuple[float, float, float]]] = {}
    for det in detections or []:
        track = _det_field(det, "tracker_id")
        name = str(_det_field(det, "class_name") or "person").lower()
        if track is None or name not in {"person", "athlete"}:
            continue
        try:
            t = float(_det_field(det, "time_sec"))
            x1, _y1, x2, _y2 = (float(v) for v in _det_field(det, "xyxy"))
            width = float(_det_field(det, "frame_width") or 0) or 1.0
        except (TypeError, ValueError):
            continue
        tracks.setdefault(track, []).append((t, (x1 + x2) / 2.0, width))
    out: list[dict[str, Any]] = []
    for track, points in tracks.items():
        points.sort()
        start, end = points[0][0], points[-1][0]
        span = end - start
        if span < _MISSED_RIDE_MIN_SPAN_SEC:
            continue
        travel = sum(abs(b[1] - a[1]) / b[2] for a, b in zip(points, points[1:]))
        if travel < _MISSED_RIDE_MIN_TRAVEL_FRAMES:
            continue
        covered = sum(max(0.0, min(end, b) - max(start, a)) for a, b in windows)
        share = min(1.0, covered / span) if span > 0 else 1.0
        if share > _MISSED_RIDE_MAX_COVERED:
            continue
        out.append({"track_id": str(track), "start": round(start, 1), "end": round(end, 1),
                    "span": round(span, 1), "travel_frames": round(travel, 2), "covered": round(share, 2)})
    return sorted(out, key=lambda c: -c["span"])


def report_ride_coverage(video_path: str, people: list[dict[str, Any]], detections: list) -> list[dict[str, Any]]:
    """Print who the analyzer saw but gave no ride to, and long moving tracks outside every ride."""
    name = Path(str(video_path)).name
    for person in people:
        if person.get("events"):
            continue
        print(f"   👤 no ride from the analyzer: {name} {person.get('id')} "
              f"\"{str(person.get('description') or '')[:70]}\" reason={person.get('no_output_reason')}")
    candidates = missed_ride_candidates(people, detections)
    for cand in candidates[:3]:
        print(f"   🔎 possible missed ride: {name} track {cand['track_id']} {cand['start']}-{cand['end']}s "
              f"(moved {cand['travel_frames']} frame widths, {int(cand['covered'] * 100)}% inside kept rides)")
        _funnel.record("possible_missed_ride", source=name, **cand)
    return candidates


def filter_session_result_for_performance_reel(result: dict[str, Any]) -> dict[str, Any]:
    """Preserve every detected athlete while filtering only their event list.

    Empty athlete rows remain as accountability evidence and are ignored later by
    identity clustering, which already requires at least one usable event.
    """
    activity = str(result.get("activity", ""))
    people: list[dict[str, Any]] = []
    registry: list[dict[str, Any]] = []
    for index, raw_person in enumerate(result.get("persons", []) or []):
        if not isinstance(raw_person, dict):
            continue
        person = dict(raw_person)
        original_events = [event for event in person.get("events", []) or [] if isinstance(event, dict)]
        events = [event for event in original_events if keep_event_for_performance_reel(event, activity)]
        person_id = str(person.get("id") or f"detected_person_{index:03d}")
        person["id"] = person_id
        person["events"] = events
        no_output_reason = None if events else _no_output_reason_for_person(person, activity)
        if no_output_reason:
            person["no_output_reason"] = no_output_reason
        people.append(person)
        registry.append({
            "person_id": person_id,
            "description": str(person.get("description") or "unknown athlete"),
            "detected_action_count": len(original_events),
            "retained_action_count": len(events),
            "no_output_reason": no_output_reason,
        })
    return {**result, "persons": people, "detected_athlete_registry": registry}


def should_prepend_teaser(events: list[dict[str, Any]]) -> bool:
    """Performance reels must not visually duplicate a complete action as a teaser."""
    return not any(
        str(event.get("performance_reel_contract") or "") == "all_usable_waves_per_athlete_v1"
        for event in events or []
        if isinstance(event, dict)
    )

def _source(event: dict[str, Any]) -> str:
    return str(
        event.get("_src")
        or event.get("source")
        or event.get("source_video")
        or event.get("video")
        or ""
    )


def _number(value: Any, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _event_duration(event: dict[str, Any]) -> float:
    return max(0.0, _number(event.get("end")) - _number(event.get("start")))


def _slowmo_eligible(event: dict[str, Any]) -> bool:
    edit = event.get("edit") if isinstance(event.get("edit"), dict) else {}
    return bool(edit.get("slowmo")) and _number(event.get("score")) >= 8


def _group_duration(events: list[dict[str, Any]], slowmo_capable: bool, xfade_dur: float) -> float:
    if not events:
        return 0.0
    base = sum(_event_duration(event) for event in events)
    base -= xfade_dur * max(0, len(events) - 1)
    eligible = [event for event in events if slowmo_capable and _slowmo_eligible(event)]
    if eligible:
        climax = max(eligible, key=lambda event: _number(event.get("score"), 0.0))
        raw = _event_duration(climax)
        score = int(_number(climax.get("score"), 8.0))
        if score >= 9:
            slow_fraction, slow_factor = 0.50, 2.5
        else:
            slow_fraction, slow_factor = 0.40, 2.0
        base += raw * (slow_fraction * slow_factor - slow_fraction)
    return max(0.0, base)


def partition_complete_performance_reels(
    events: list[dict[str, Any]],
    slowmo_capable: bool,
    target_max: float = MAX_PERFORMANCE_REEL_SEC,
    *,
    xfade_dur: float = 0.25,
    single_part: bool = False,
) -> list[list[dict[str, Any]]]:
    """Pack every whole ride and split only between rides before 90 seconds.

    single_part (operator rule 2026-11-07, one reel per athlete): every ride goes into one part, whatever the
    total length; rides keep their source/time order and annotation."""
    if not events:
        return []

    requested_budget = min(
        MAX_PERFORMANCE_REEL_SEC,
        max(4.0, _number(target_max, MAX_PERFORMANCE_REEL_SEC)),
    )
    budget = max(4.0, requested_budget - RENDERED_TIMELINE_RESERVED_SECONDS)
    source_order: dict[str, int] = {}
    indexed: list[tuple[int, dict[str, Any]]] = []
    for index, event in enumerate(events):
        source = _source(event)
        source_order.setdefault(source, len(source_order))
        indexed.append((index, event))

    ordered = [
        event
        for _, event in sorted(
            indexed,
            key=lambda pair: (
                source_order[_source(pair[1])],
                _number(pair[1].get("start")),
                pair[0],
            ),
        )
    ]

    groups: list[list[dict[str, Any]]] = []
    current: list[dict[str, Any]] = []
    for event in ordered:
        if single_part:
            current.append(event)
            continue
        standalone_duration = _group_duration([event], slowmo_capable, xfade_dur)
        if standalone_duration > budget:
            event_id = event.get("event_id") or event.get("id") or "unknown"
            raise PerformanceReelPackingError(
                "performance_reel_packing_blocked: complete ride "
                f"{event_id} requires {standalone_duration:.2f}s, exceeding "
                f"the {budget:.2f}s whole-wave reel budget"
            )
        proposed = [*current, event]
        if current and _group_duration(proposed, slowmo_capable, xfade_dur) > budget:
            groups.append(current)
            current = [event]
        else:
            current = proposed
    if current:
        groups.append(current)

    part_count = len(groups)
    total_wave_count = len(ordered)
    annotated: list[list[dict[str, Any]]] = []
    running_wave_index = 0
    for part_index, group in enumerate(groups, start=1):
        estimated_duration = round(_group_duration(group, slowmo_capable, xfade_dur) + RENDERED_TIMELINE_RESERVED_SECONDS, 3)
        part: list[dict[str, Any]] = []
        for event in group:
            running_wave_index += 1
            cov_prof = coverage_profile(event, str(event.get("sport", "")))
            contract_id = cov_prof.coverage_contract_id if cov_prof is not None else "all_usable_waves_per_athlete_v1"
            part.append(
                {
                    **event,
                    "performance_reel_contract": contract_id,
                    "performance_reel_part": part_index,
                    "performance_reel_part_count": part_count,
                    "performance_reel_wave_index": running_wave_index,
                    "performance_reel_wave_count": len(group),
                    "performance_reel_total_wave_count": total_wave_count,
                    "performance_reel_estimated_part_duration": estimated_duration,
                }
            )
        annotated.append(part)
    return annotated


def _surf_events(events: list[dict[str, Any]]) -> bool:
    return any(is_surf_event(event, str(event.get("sport", ""))) for event in events)


def _coverage_events(events: list[dict[str, Any]]) -> bool:
    return any(coverage_profile(event, str(event.get("sport", ""))) is not None for event in events)


def _filter_surf_qa_defects(defects: list[dict[str, Any]]) -> list[dict[str, Any]]:
    kept: list[dict[str, Any]] = []
    for defect in defects:
        defect_type = str(defect.get("type", "")).upper()
        if defect_type in _HARD_REJECT_DEFECTS | _REPAIR_WITHOUT_DROP_DEFECTS:
            kept.append(defect)
    return kept


def _patch_prompt_and_filters() -> None:
    from pipeline import analyzer_score_guard
    from pipeline import runtime_quality
    from pipeline.stages import analyzer, feedback

    if _SURF_PROMPT_OVERRIDE not in str(getattr(analyzer, "_IDENTITY_PROMPT", "")):
        analyzer._IDENTITY_PROMPT = str(analyzer._IDENTITY_PROMPT) + _SURF_PROMPT_OVERRIDE

    def filter_events(events: list[dict[str, Any]], activity: str = "") -> list[dict[str, Any]]:
        return [event for event in events if keep_event_for_performance_reel(event, activity)]

    def filter_session_result(result: dict[str, Any]) -> dict[str, Any]:
        return filter_session_result_for_performance_reel(result)

    def filter_single_result(result: dict[str, Any]) -> dict[str, Any]:
        activity = str(result.get("activity", ""))
        return {
            **result,
            "events": filter_events(list(result.get("events", []) or []), activity),
        }

    analyzer_score_guard.filter_events = filter_events
    analyzer_score_guard.filter_session_result = filter_session_result
    analyzer_score_guard.filter_single_result = filter_single_result

    def harden_session_result(video_path: str, result: dict[str, Any]) -> dict[str, Any]:
        activity = str(result.get("activity", ""))
        hardened_people: list[dict[str, Any]] = []
        dropped_events = 0
        dropped_people = 0
        detections: list | None = None  # loaded once, only when a person keeps events
        for person in result.get("persons", []) or []:
            events: list[dict[str, Any]] = []
            for event in list(person.get("events", []) or []):
                if not keep_event_for_performance_reel(event, activity):
                    dropped_events += 1
                    _funnel.record_left_out(video_path, event, "no_ride_established", person_id=person.get("id"))
                    continue
                normalized = runtime_quality._normalize_event_crop(event)
                if normalized is None:
                    dropped_events += 1
                    _funnel.record_left_out(video_path, event, "athlete_outside_safe_frame", person_id=person.get("id"))
                    continue
                events.append(normalized)
            if not events:
                dropped_people += 1
                runtime_quality._safe_remove(person.get("thumbnail"))
                reason = _no_output_reason_for_person(person, activity)
                _funnel.record("person_without_usable_events", source=Path(video_path).name,
                               person_id=str(person.get("id") or ""), reason=reason,
                               events_before=len(person.get("events", []) or []))
                hardened_people.append({
                    **person,
                    "events": [],
                    "no_output_reason": reason,
                })
                continue
            if detections is None:
                detections = runtime_quality._load_detections(video_path)
            # Same identity image as the base hardening (contact sheet of the tracked box, else one crop).
            hardened = runtime_quality.attach_identity_image(video_path, {**person, "events": events}, detections)
            hardened_people.append(hardened)
        try:
            if detections is None:
                detections = runtime_quality._load_detections(video_path)
            candidates = report_ride_coverage(video_path, hardened_people, detections)
        except Exception as exc:  # a report must never fail the analysis
            logger.debug("ride coverage report unavailable: %s", exc)
            candidates = []
        try:
            from pipeline.missed_moment_rescue import rescue_missed_moments

            for person in rescue_missed_moments(video_path, hardened_people, candidates, detections or [], activity):
                events = [e for e in (runtime_quality._normalize_event_crop(ev) for ev in person["events"]) if e]
                # Each rescued event passes the same admission on its own (one eligible event used to carry any
                # ineligible sibling through).
                events = [e for e in events if keep_event_for_performance_reel(e, activity)]
                if not events:
                    continue
                hardened_people.append(runtime_quality.attach_identity_image(
                    video_path, {**person, "events": events}, detections or []))
                _funnel.record("missed_moment_rescued", source=Path(video_path).name, person_id=person["id"],
                               start=events[0].get("start"), end=events[0].get("end"), kind=events[0].get("moment_kind"))
        except Exception as exc:  # a second look must never fail the analysis
            logger.warning("missed-moment rescue unavailable: %s", exc)
        try:
            from pipeline.missed_moment_rescue import find_earlier_starts

            find_earlier_starts(video_path, hardened_people, detections or [], activity)
        except Exception as exc:  # a second look must never fail the analysis
            logger.warning("earlier-start check unavailable: %s", exc)
        if dropped_events or dropped_people:
            print(
                "🧹 Performance coverage guard: dropped "
                f"{dropped_events} explicit no-ride/framing-risk event(s) and "
                f"{dropped_people} athlete(s) with no usable events"
            )
        registry = [
            {
                "person_id": str(person.get("id") or ""),
                "description": str(person.get("description") or "unknown athlete"),
                "detected_action_count": len(person.get("events", []) or []),
                "retained_action_count": len(person.get("events", []) or []),
                "no_output_reason": person.get("no_output_reason"),
            }
            for person in hardened_people
        ]
        return {**result, "persons": hardened_people, "detected_athlete_registry": registry}

    runtime_quality._harden_session_result = harden_session_result
    feedback.get_negative_feedback_hint = lambda: ""
    if hasattr(analyzer, "get_negative_feedback_hint"):
        analyzer.get_negative_feedback_hint = lambda: ""


def _one_reel_per_athlete() -> bool:
    import os
    return os.getenv("SPORTREEL_ONE_REEL_PER_ATHLETE", "1").strip().lower() not in {"0", "false", "no", "off"}


def _patch_editor() -> None:
    from pipeline.final_duplicate_guard import remove_duplicate_events
    from pipeline.stages import editor

    if getattr(editor, _INSTALLED_FLAG, False):
        return
    original_partition = editor._partition_events

    def partition(events, slowmo_capable, target_max=MAX_PERFORMANCE_REEL_SEC):
        event_list = list(events or [])
        if not _surf_events(event_list):
            return original_partition(event_list, slowmo_capable, target_max)
        deduplicated = remove_duplicate_events(event_list)
        return partition_complete_performance_reels(
            deduplicated,
            bool(slowmo_capable),
            target_max=target_max,
            xfade_dur=float(getattr(editor, "XFADE_DUR", 0.25)),
            single_part=_one_reel_per_athlete(),
        )

    editor._partition_events = partition
    setattr(editor, _INSTALLED_FLAG, True)


def _patch_qa_policy() -> None:
    import pipeline.qa_gate_policy as qa_policy

    if getattr(qa_policy, _INSTALLED_FLAG, False):
        return
    original_final = qa_policy.build_final_qa_diagnostics

    def final_diagnostics(qa, *, retry_count, reel_path="", was_flagged=False):
        diagnostics, blocked = original_final(
            qa,
            retry_count=retry_count,
            reel_path=reel_path,
            was_flagged=was_flagged,
        )
        if qa.get("verdict") != "PASS":
            blocked = True
            diagnostics = {
                **diagnostics,
                "decision": "blocked_review_required",
                "qa_review_required": True,
            }
            reasons = list(diagnostics.get("approval_blocked_reasons") or [])
            if not reasons:
                reasons.append("QA_FAIL: Reel did not pass final quality review.")
            diagnostics["approval_blocked_reasons"] = reasons
            review_reasons = list(diagnostics.get("review_required_reasons") or [])
            if "QA_FAIL" not in review_reasons:
                review_reasons.append("QA_FAIL")
            diagnostics["review_required_reasons"] = review_reasons
        return diagnostics, blocked

    qa_policy.build_final_qa_diagnostics = final_diagnostics
    original_patch_orchestrator = qa_policy._patch_orchestrator

    def patch_orchestrator(orchestrator: Any) -> None:
        original_patch_orchestrator(orchestrator)
        if getattr(orchestrator, _ORCHESTRATOR_FLAG, False):
            return
        original_apply = orchestrator._apply_qa_fixes

        def preserve_complete_rides(ordered_events, defects):
            events = list(ordered_events or [])
            defect_rows = list(defects or [])
            if not _coverage_events(events):
                return original_apply(events, defect_rows)
            allowed = _filter_surf_qa_defects(defect_rows)
            if not allowed:
                logger.info(
                    "Preserving %d complete athlete action(s): QA defects require trim/review, not deletion",
                    len([event for event in events if not event.get("_teaser")]),
                )
                return events, False
            return original_apply(events, allowed)

        orchestrator._apply_qa_fixes = preserve_complete_rides
        setattr(orchestrator, _ORCHESTRATOR_FLAG, True)

    qa_policy._patch_orchestrator = patch_orchestrator
    existing = sys.modules.get("pipeline.orchestrator")
    if existing is not None:
        patch_orchestrator(existing)
    setattr(qa_policy, _INSTALLED_FLAG, True)


def install() -> None:
    """Install the coverage, packing, QA, prompt, and feedback policy."""
    _patch_prompt_and_filters()
    _patch_editor()
    _patch_qa_policy()
