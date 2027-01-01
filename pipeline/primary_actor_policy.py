"""Sport-agnostic primary-athlete continuity policy.

A personal reel is centered on one target athlete; it does not require an empty
frame or a solo action. Teammates, opponents, officials, bystanders, and even
another surfer on the same wave are allowed when the target athlete remains the
clear, continuous subject and the featured action is attributable to them.
"""
from __future__ import annotations

from typing import Any

PRIMARY_ACTOR_UNCLEAR = "PRIMARY_ACTOR_UNCLEAR"
IDENTITY_SWITCH = "IDENTITY_SWITCH"
PRIMARY_ACTOR_OCCLUDED = "PRIMARY_ACTOR_OCCLUDED"
MIN_PRIMARY_ACTOR_CONFIDENCE = 0.55
MEASURED_CONTINUITY = 0.75   # the share of frames the action look needs too (action_validity_runtime.MIN_PRESENT_RATIO)
FOCUSED_SUBWINDOW_SCOPE = "focused_subwindow"
FOCUSED_SUBWINDOW_PENDING_SCOPE = "focused_subwindow_pending_validation"

_BAD_STATUS_VALUES = {
    "ambiguous",
    "unclear",
    "unknown",
    "lost",
    "switched",
    "identity_switch",
    "target_lost",
    "occluded",
    "blocked",
}

_STABLE_STATUS_VALUES = {
    "clear",
    "continuous",
    "followed",
    "stable",
    "tracked",
}

# These are true identity/continuity failures and remain blocking regardless of
# how many other people are visible.
_TRUE_AMBIGUITY_FIELDS = (
    "primary_actor_unclear",
    "actor_ambiguous",
    "identity_switch",
    "identity_switch_detected",
    "target_lost",
    "primary_actor_lost",
    "target_occluded_at_key_moment",
    "primary_actor_occluded_at_key_moment",
    "critical_occlusion",
)

# Active people around the target are context, not an automatic identity defect.
# They become blocking only when the target athlete is not clearly attributable.
_ACTIVE_CONTEXT_FIELDS = (
    "multiple_active_subjects",
    "competing_active_subjects",
    "competing_primary_actors",
)


def _bool(value: Any) -> bool | None:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        value = value.strip().lower()
        if value in {"true", "yes", "1"}:
            return True
        if value in {"false", "no", "0"}:
            return False
    return None


def _float(value: Any) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _status(value: Any) -> str:
    return str(value or "").strip().lower().replace("-", "_").replace(" ", "_")


def primary_actor_id(event: dict[str, Any]) -> str | None:
    for key in (
        "target_track_id",
        "primary_track_id",
        "athlete_track_id",
        "track_id",
        "athlete_id",
        "person_id",
    ):
        value = event.get(key)
        if value is not None and str(value).strip():
            return str(value).strip()
    return None


def primary_actor_confidence(event: dict[str, Any]) -> float | None:
    for key in ("primary_actor_confidence", "identity_confidence", "target_confidence"):
        value = _float(event.get(key))
        if value is not None:
            return max(0.0, min(1.0, value))
    return None


def explicit_primary_actor_clear(event: dict[str, Any]) -> bool | None:
    for key in ("primary_actor_clear", "target_actor_clear", "main_athlete_clear"):
        value = _bool(event.get(key))
        if value is not None:
            return value
    return None


def _identity_statuses(event: dict[str, Any]) -> list[str]:
    return [
        _status(event.get(key))
        for key in ("primary_actor_status", "identity_continuity", "actor_tracking_status")
        if _status(event.get(key))
    ]


def _active_context_present(event: dict[str, Any]) -> bool:
    return any(_bool(event.get(key)) is True for key in _ACTIVE_CONTEXT_FIELDS)


def _target_is_clearly_centered(event: dict[str, Any]) -> bool:
    """Require positive attribution evidence when other athletes are active.

    An athlete ID by itself is not proof that the camera and action remain centered
    on that athlete. Group plays and shared waves require all four positive signals:
    canonical target identity, explicit actor clarity, stable continuity, and a
    confidence value at or above the policy threshold.
    """
    clear = explicit_primary_actor_clear(event)
    confidence = primary_actor_confidence(event)
    statuses = _identity_statuses(event)
    has_bad_status = any(value in _BAD_STATUS_VALUES for value in statuses)
    has_stable_status = any(value in _STABLE_STATUS_VALUES for value in statuses)
    has_identity = primary_actor_id(event) is not None
    return (
        not has_bad_status
        and has_identity
        and clear is True
        and has_stable_status
        and confidence is not None
        and confidence >= MIN_PRIMARY_ACTOR_CONFIDENCE
    )


def _measured_as_the_subject(event: dict[str, Any], continuity: float | None) -> bool:
    """The tracker followed the bound athlete through the window, and two looks at crops of that track alone both saw
    the action performed. That outweighs a missing or hesitant word of the analyzer about who the subject is (0126: a
    full ride, tracked in every frame, was taken out of its reel). An explicit defect still blocks, see above."""
    seen = event.get("action_validity")
    return (primary_actor_id(event) is not None and continuity is not None and continuity >= MEASURED_CONTINUITY
            and isinstance(seen, dict) and seen.get("verdict") == "VALID" and bool(seen.get("passes")))


def _centered_evidence_gaps(event: dict[str, Any]) -> list[str]:
    gaps: list[str] = []
    if primary_actor_id(event) is None:
        gaps.append("primary_actor_id:missing")
    if explicit_primary_actor_clear(event) is not True:
        gaps.append("primary_actor_clear:not_proven")
    statuses = _identity_statuses(event)
    if not any(value in _STABLE_STATUS_VALUES for value in statuses):
        gaps.append("identity_continuity:not_proven_stable")
    confidence = primary_actor_confidence(event)
    if confidence is None:
        gaps.append("primary_actor_confidence:missing")
    elif confidence < MIN_PRIMARY_ACTOR_CONFIDENCE:
        gaps.append(f"primary_actor_confidence:{confidence:.3f}")
    return gaps


def normalize_focused_subwindow_evidence(event: dict[str, Any]) -> dict[str, Any]:
    """Scope broad-window defects without manufacturing new identity evidence.

    Selecting a narrower time window is an edit decision, not an observation. Broad
    ambiguity flags are retained for audit and removed from the focused evaluation,
    but positive clarity, continuity, and confidence must be recomputed from sidecar
    detections on the new window before publication.
    """
    normalized = dict(event)
    normalized["broad_window_ambiguity_reasons"] = ambiguity_reasons(event)
    for key in (*_TRUE_AMBIGUITY_FIELDS, *_ACTIVE_CONTEXT_FIELDS):
        normalized[key] = False
    for key in (
        "primary_actor_clear",
        "target_actor_clear",
        "main_athlete_clear",
        "identity_continuity",
        "primary_actor_status",
        "actor_tracking_status",
        "primary_actor_confidence",
        "target_confidence",
    ):
        normalized.pop(key, None)
    normalized.update({
        "primary_actor_evidence_scope": FOCUSED_SUBWINDOW_PENDING_SCOPE,
        "focused_subwindow_requires_validation": True,
        "competing_active_subjects": False,
        "target_occluded_at_key_moment": False,
    })
    return normalized


def ambiguity_reasons(event: dict[str, Any]) -> list[str]:
    reasons: list[str] = []
    for key in _TRUE_AMBIGUITY_FIELDS:
        if _bool(event.get(key)) is True:
            reasons.append(key)

    for key in ("primary_actor_status", "identity_continuity", "actor_tracking_status"):
        value = _status(event.get(key))
        if value in _BAD_STATUS_VALUES:
            reasons.append(f"{key}:{value}")

    clear = explicit_primary_actor_clear(event)
    if clear is False:
        reasons.append("primary_actor_clear:false")

    confidence = primary_actor_confidence(event)
    if confidence is not None and confidence < MIN_PRIMARY_ACTOR_CONFIDENCE:
        reasons.append(f"primary_actor_confidence:{confidence:.3f}")

    # Multiple people may all be actively participating in the same play or wave.
    # Allow that context only with positive centrality/identity evidence. Missing
    # fields fail closed instead of letting an athlete_id alone imply ownership.
    if _active_context_present(event) and not _target_is_clearly_centered(event):
        reasons.extend(_centered_evidence_gaps(event))
        for key in _ACTIVE_CONTEXT_FIELDS:
            if _bool(event.get(key)) is True:
                reasons.append(key)

    pending_focused_validation = (
        event.get("primary_actor_evidence_scope") == FOCUSED_SUBWINDOW_PENDING_SCOPE
        or _bool(event.get("focused_subwindow_requires_validation")) is True
    )
    if pending_focused_validation:
        reasons.append("focused_subwindow_validation_required")

    # Do not reapply natural-language ambiguity phrases from the broad source window
    # after a focused rescue. Deterministic sidecar evidence is still mandatory.
    if event.get("primary_actor_evidence_scope") not in {
        FOCUSED_SUBWINDOW_SCOPE,
        FOCUSED_SUBWINDOW_PENDING_SCOPE,
    }:
        text = f"{event.get('description', '')} {event.get('notes', '')}".lower()
        phrases = {
            "identity switches": "identity_switch_description",
            "switches to another player": "identity_switch_description",
            "switches to another athlete": "identity_switch_description",
            "loses track of the target": "target_lost_description",
            "primary athlete is unclear": "primary_actor_unclear_description",
            "target is obscured at the key moment": "primary_actor_occluded_description",
            "cannot tell which player": "primary_actor_unclear_description",
        }
        for phrase, code in phrases.items():
            if phrase in text:
                reasons.append(code)

    return list(dict.fromkeys(reasons))


def blocking_defect_type(reasons: list[str]) -> str:
    joined = " ".join(reasons)
    if "switch" in joined:
        return IDENTITY_SWITCH
    if "occlu" in joined:
        return PRIMARY_ACTOR_OCCLUDED
    return PRIMARY_ACTOR_UNCLEAR


def classify_primary_actor(
    event: dict[str, Any],
    *,
    visible_subject_count: int = 0,
    primary_continuity_ratio: float | None = None,
) -> dict[str, Any]:
    """Classify whether the featured athlete remains centered and followable.

    Additional visible or active people are explicitly non-blocking. The decision
    becomes review-required only when identity, continuity, or action attribution
    to the featured athlete is uncertain.
    """
    reasons = ambiguity_reasons(event)
    actor_id = primary_actor_id(event)
    clear = explicit_primary_actor_clear(event)
    confidence = primary_actor_confidence(event)
    pending_focused_validation = (
        event.get("primary_actor_evidence_scope") == FOCUSED_SUBWINDOW_PENDING_SCOPE
        or _bool(event.get("focused_subwindow_requires_validation")) is True
    )
    if (
        pending_focused_validation
        and actor_id is not None
        and primary_continuity_ratio is not None
        and primary_continuity_ratio >= 0.50
    ):
        reasons = [
            reason for reason in reasons
            if reason != "focused_subwindow_validation_required"
        ]
        clear = True
        confidence = max(MIN_PRIMARY_ACTOR_CONFIDENCE, confidence or 0.0)

    if primary_continuity_ratio is not None and primary_continuity_ratio < 0.50:
        reasons.append(f"primary_continuity_ratio:{primary_continuity_ratio:.3f}")

    if reasons:
        defect_type = blocking_defect_type(reasons)
        return {
            "decision": "review_required",
            "reason": "primary_actor_not_reliably_followable",
            "defect_type": defect_type,
            "primary_actor_id": actor_id,
            "primary_actor_clear": clear,
            "primary_actor_confidence": confidence,
            "primary_continuity_ratio": primary_continuity_ratio,
            "visible_subject_count": visible_subject_count,
            "primary_athlete_centered": False,
            "other_people_allowed": False,
            "background_people_allowed": False,
            "ambiguity_reasons": list(dict.fromkeys(reasons)),
        }

    # Multiple visible athletes require positive attribution; an ID alone is
    # not evidence that the featured action belongs to the chosen athlete.
    if visible_subject_count > 1 and not (
        _target_is_clearly_centered(event)
        or _measured_as_the_subject(event, primary_continuity_ratio)
        or (pending_focused_validation and actor_id is not None
            and primary_continuity_ratio is not None
            and primary_continuity_ratio >= 0.50)
    ):
        reasons = _centered_evidence_gaps(event)
        if primary_continuity_ratio is None or primary_continuity_ratio < 0.50:
            reasons.append("primary_continuity:not_proven")
        return {
            "decision": "review_required",
            "reason": "primary_actor_not_proven_among_multiple_subjects",
            "defect_type": PRIMARY_ACTOR_UNCLEAR,
            "primary_actor_id": actor_id,
            "primary_actor_clear": clear,
            "primary_actor_confidence": confidence,
            "primary_continuity_ratio": primary_continuity_ratio,
            "visible_subject_count": visible_subject_count,
            "primary_athlete_centered": False,
            "other_people_allowed": False,
            "background_people_allowed": False,
            "ambiguity_reasons": list(dict.fromkeys(reasons)),
        }

    if actor_id or clear is True or (primary_continuity_ratio is not None and primary_continuity_ratio >= 0.50):
        return {
            "decision": "allowed_primary_actor_clear",
            "reason": "primary_athlete_centered_other_people_allowed",
            "primary_actor_id": actor_id,
            "primary_actor_clear": clear,
            "primary_actor_confidence": confidence,
            "primary_continuity_ratio": primary_continuity_ratio,
            "visible_subject_count": visible_subject_count,
            "primary_athlete_centered": True,
            "other_people_allowed": visible_subject_count > 1,
            "background_people_allowed": visible_subject_count > 1,
            "ambiguity_reasons": [],
        }

    if visible_subject_count <= 1:
        return {
            "decision": "allowed_single_visible_subject",
            "reason": "single_visible_subject",
            "primary_actor_id": actor_id,
            "visible_subject_count": visible_subject_count,
            "primary_athlete_centered": True,
            "other_people_allowed": False,
            "background_people_allowed": False,
            "ambiguity_reasons": [],
        }

    return {
        "decision": "review_required",
        "reason": "primary_actor_unknown_among_multiple_visible_subjects",
        "defect_type": PRIMARY_ACTOR_UNCLEAR,
        "primary_actor_id": None,
        "visible_subject_count": visible_subject_count,
        "primary_athlete_centered": False,
        "other_people_allowed": False,
        "background_people_allowed": False,
        "ambiguity_reasons": ["primary_actor_unknown"],
    }


def merge_gate_defect_into_qa(
    event: dict[str, Any],
    gate: dict[str, Any],
    *,
    default_defect_type: str,
    overall_fallback: str,
) -> dict[str, Any]:
    """Merge one blocking actor-gate defect into the event QA payload.

    Both native-video and sidecar continuity gates use this path so their persisted
    block reasons and QA state cannot drift apart.
    """
    defect = gate.get("defect")
    if not isinstance(defect, dict):
        return event
    qa_gate = dict(event.get("qa_gate") or {})
    defects = [*qa_gate.get("defects", []), defect]
    reason_code = str(defect.get("type") or default_defect_type)
    reasons = [*qa_gate.get("review_required_reasons", [])]
    if reason_code not in reasons:
        reasons.append(reason_code)
    blocked = [*qa_gate.get("approval_blocked_reasons", [])]
    note = str(defect.get("note") or "").strip()
    block_reason = f"{reason_code}: {note}" if note else reason_code
    if block_reason not in blocked:
        blocked.append(block_reason)
    qa_gate.update({
        "decision": "blocked_review_required",
        "final_verdict": "FAIL",
        "qa_review_required": True,
        "critical_defect_count": max(1, int(qa_gate.get("critical_defect_count") or 0) + 1),
        "review_required_reasons": reasons,
        "approval_blocked_reasons": blocked,
        "defects": defects,
        "overall": qa_gate.get("overall") or overall_fallback,
    })
    return {**event, "qa_gate": qa_gate}
