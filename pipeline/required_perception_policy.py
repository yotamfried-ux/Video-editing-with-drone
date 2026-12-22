"""Make detector/tracker evidence mandatory for every production analysis.

SportReel uses Gemini for semantic understanding, but athlete localization and
continuity must be backed by computer-vision detections. A run therefore fails
closed when the producer is unavailable, the sidecar is empty, an analyzed event
cannot be linked to a tracked detection, or a multi-person event is not explicitly
bound to the featured athlete's tracker ID.
"""
from __future__ import annotations

import os
import sys
from typing import Any

from integrations import event_funnel as _funnel

_DEFAULT_MODEL = "yolo11s.pt"
_DEFAULT_TRACKER = "botsort.yaml"
_DEFAULT_COMMAND = (
    f"{sys.executable} scripts/generate_perception_sidecar.py "
    "{video_path} {sidecar_path} --backend ultralytics"
)
_BINDING_FIELDS = ("target_track_id", "primary_track_id", "athlete_track_id")
_VISIBLE_TRACK_FIELDS = (
    "visible_track_ids",
    "all_visible_track_ids",
    "source_window_track_ids",
)
_INSTALLED = False


def _track_id(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _visible_track_ids(event: dict[str, Any]) -> set[str]:
    visible: set[str] = set()
    for field in _VISIBLE_TRACK_FIELDS:
        raw = event.get(field)
        values = raw if isinstance(raw, (list, tuple, set)) else [raw]
        visible.update(
            track_id
            for value in values
            if (track_id := _track_id(value)) is not None
        )
    return visible


def _explicit_featured_track_id(event: dict[str, Any]) -> str | None:
    values = {
        track_id
        for field in _BINDING_FIELDS
        if (track_id := _track_id(event.get(field))) is not None
    }
    return next(iter(values)) if len(values) == 1 else None


def _event_has_required_evidence(event: dict[str, Any]) -> bool:
    selected_track = _track_id(event.get("track_id"))
    if not bool(
        event.get("perception_evidence_status") == "tracker_sidecar"
        and selected_track is not None
        and event.get("bbox_xyxy") is not None
        and event.get("perception_frame_width")
        and event.get("perception_frame_height")
    ):
        return False

    visible_tracks = _visible_track_ids(event)
    if visible_tracks and selected_track not in visible_tracks:
        return False

    # In a multi-person window, the highest-confidence detection is not enough:
    # it may belong to a bystander. Require an upstream identity/actor decision to
    # name the featured track, then ensure perception selected that same track.
    if len(visible_tracks) > 1:
        return _explicit_featured_track_id(event) == selected_track

    return True


def install() -> None:
    """Force perception on and reject evidence-free or unbound events."""
    global _INSTALLED
    if _INSTALLED:
        return

    from pipeline.perception import runtime

    os.environ["SPORTREEL_REQUIRE_PERCEPTION"] = "1"
    if not os.getenv("SPORTREEL_PERCEPTION_COMMAND", "").strip():
        os.environ["SPORTREEL_PERCEPTION_COMMAND"] = _DEFAULT_COMMAND
    if not os.getenv("SPORTREEL_ULTRALYTICS_MODEL", "").strip():
        os.environ["SPORTREEL_ULTRALYTICS_MODEL"] = _DEFAULT_MODEL
    if not os.getenv("SPORTREEL_ULTRALYTICS_TRACKER", "").strip():
        os.environ["SPORTREEL_ULTRALYTICS_TRACKER"] = _DEFAULT_TRACKER
    if not os.getenv("SPORTREEL_ULTRALYTICS_FPS", "").strip():
        os.environ["SPORTREEL_ULTRALYTICS_FPS"] = "30"

    runtime.perception_required = lambda: True

    original_reusable = runtime._is_reusable_sidecar

    def reusable_with_detections(summary: dict[str, Any]) -> bool:
        try:
            detection_count = int(summary.get("detection_count") or 0)
        except (TypeError, ValueError):
            detection_count = 0
        # A self-asserted empty-scene flag is not independent evidence.
        # validate_sidecar() upgrades legacy flags to review_required only.
        is_review = summary.get("classification") == "review_required"
        return original_reusable(summary) and (detection_count > 0 or is_review)

    runtime._is_reusable_sidecar = reusable_with_detections

    original_enrich = runtime.enrich_session_with_sidecar

    def enrich_and_require(session: dict[str, Any], video_path: str) -> dict[str, Any]:
        enriched = original_enrich(session, video_path)
        if enriched.get("empty_scene_verified") or enriched.get("perception_evidence_status") == "empty_scene":
            return enriched
        if enriched.get("perception_evidence_status") == "review_required":
            # This is an explicit NO-PUBLISH decision for this source, NOT an
            # empty-scene verdict. Other videos in the batch continue normally.
            return enriched
        missing: list[str] = []
        valid_event_count = 0
        updated_persons: list[dict[str, Any]] = []
        for person_index, person in enumerate(enriched.get("persons", []) or []):
            events = list(person.get("events", []) or [])
            valid_events: list[dict[str, Any]] = []
            for event_index, event in enumerate(events):
                if _event_has_required_evidence(event):
                    valid_events.append(event)
                    valid_event_count += 1
                else:
                    missing.append(f"person={person_index},event={event_index}")
                    # The ride is left out of the reel, never silently: the decision audit reads this row, so the
                    # athlete is accounted for (internet-surf-1: one such event of three failed a whole run).
                    window = event.get("analyzer_window") if isinstance(event.get("analyzer_window"), dict) else event
                    _funnel.record("event_without_track_evidence", source=os.path.basename(str(video_path)),
                                   person_id=str(person.get("id") or ""), event_uid=event.get("event_uid"),
                                   event_type=event.get("type"), start=window.get("start"), end=window.get("end"),
                                   reason="insufficient_track_evidence")
            if events and not valid_events:
                updated_persons.append({
                    **person,
                    "events": [],
                    "no_output_reason": person.get("no_output_reason") or "insufficient_track_evidence",
                })
            elif len(valid_events) != len(events):
                updated_persons.append({**person, "events": valid_events})
            else:
                updated_persons.append(person)
        if missing and valid_event_count == 0:
            preview = "; ".join(missing[:10])
            raise RuntimeError(
                "Mandatory perception evidence or featured-athlete track binding "
                f"is missing for analyzed events: {preview}"
            )
        if missing:
            return {**enriched, "persons": updated_persons}
        return enriched

    runtime.enrich_session_with_sidecar = enrich_and_require
    _INSTALLED = True


__all__ = ["install"]
