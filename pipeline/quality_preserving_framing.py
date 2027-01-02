"""Quality-first 4K framing for SportReel.

The default is a non-destructive ``contain`` render: the complete source frame is
kept inside a 2160x3840 vertical canvas. A tracked crop is an emergency repair,
not an artistic default. It is allowed only when measured detector/tracker
evidence proves that the athlete would otherwise be unreadably small, clipped by
the frame edge, or ambiguous among multiple tracked people.

Gemini edit hints never authorize crop or zoom on their own. A fixed emergency
crop is used only when the bound athlete's complete tracker trajectory stays
inside that crop; moving or insufficiently sampled tracks fall back to contain.
"""
from __future__ import annotations

import json
import logging
import math
import os
import subprocess
import threading
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path
from statistics import median
from typing import Any

from pipeline import render_failures

logger = logging.getLogger(__name__)

OUTPUT_WIDTH = 2160
OUTPUT_HEIGHT = 3840
OUTPUT_FPS = 30
MIN_TRACK_CONFIDENCE = 0.60
MIN_VISIBLE_RATIO = 0.55
SMALL_ATHLETE_HEIGHT_RATIO = 0.065
SMALL_ATHLETE_AREA_RATIO = 0.0025
AMBIGUOUS_ATHLETE_AREA_RATIO = 0.006
EDGE_MARGIN = 0.08
MAX_EMERGENCY_ZOOM = 1.30
MIN_TRAJECTORY_SAMPLES = 2
_BG_DOWNSCALE = 8
# Follow-crop: a 9:16 window that pans with the bound athlete instead of letterboxing the 16:9 frame.
# A letterboxed drone shot uses ~32% of the vertical canvas, so a surfer is a ~1.6%-tall dot and the QA
# (rightly) reports the dead bars. Disable with SPORTREEL_FOLLOW_CROP=0 to restore contain-only framing.
MAX_FOLLOW_ZOOM = 1.6
FOLLOW_MIN_SAMPLES = 3
FOLLOW_MAX_GAP_SEC = 2.0
FOLLOW_SMOOTH_SEC = 1.5
FOLLOW_MAX_KEYFRAMES = 40
FOLLOW_MIN_INSIDE_RATIO = 0.9
# Quality at a fixed CRF is set by the CRF, not the preset: a slower preset only squeezes the file a
# little more. `medium` can encode substantially more slowly than `veryfast` at the same CRF / size
# size (measured), and the 2026-10-21 production run spent ~94 of its 177 minutes in these two encodes
# (cut + compile, both previously `slow`). Override with X264_PRESET (e.g. `slow` to restore).
RENDER_X264_PRESET = os.getenv("X264_PRESET", "veryfast").strip() or "veryfast"
TRACK_CROP_PADDING_RATIO = 0.015
_INSTALLED = False
_DECISION_LOCK = threading.Lock()


@dataclass(frozen=True)
class FramingDecision:
    mode: str
    reason: str
    zoom: float
    crop_x: float
    crop_y: float
    confidence: float
    visible_ratio: float
    athlete_height_ratio: float
    athlete_area_ratio: float
    visible_track_count: int
    # follow_crop only: (source_time_sec, crop_left_px, crop_top_px) keyframes and the source frame size.
    path: tuple[tuple[float, float, float], ...] = field(default=(), repr=False)
    frame_width: float = 0.0
    frame_height: float = 0.0


def _number(value: Any, default: float = 0.0) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    return number if math.isfinite(number) else default


def _bbox_metrics(event: dict[str, Any]) -> tuple[float, float, float, float, float, float]:
    bbox = event.get("bbox_xyxy")
    width = _number(event.get("perception_frame_width") or event.get("frame_width"))
    height = _number(event.get("perception_frame_height") or event.get("frame_height"))
    if not isinstance(bbox, (list, tuple)) or len(bbox) != 4 or width <= 0 or height <= 0:
        raise RuntimeError("Mandatory perception bbox/frame dimensions are missing")
    x1, y1, x2, y2 = (_number(value) for value in bbox)
    if x2 <= x1 or y2 <= y1:
        raise RuntimeError("Mandatory perception bbox is invalid")
    center_x = max(0.0, min(1.0, ((x1 + x2) / 2.0) / width))
    center_y = max(0.0, min(1.0, ((y1 + y2) / 2.0) / height))
    height_ratio = max(0.0, (y2 - y1) / height)
    area_ratio = max(0.0, ((x2 - x1) * (y2 - y1)) / (width * height))
    return center_x, center_y, height_ratio, area_ratio, width, height


def _visible_track_count(event: dict[str, Any]) -> int:
    raw = (
        event.get("visible_track_ids")
        or event.get("all_visible_track_ids")
        or event.get("source_window_track_ids")
        or []
    )
    if isinstance(raw, (list, tuple, set)):
        return len({str(item) for item in raw if item is not None})
    return 1 if raw else 0


def _profile_height_ratio(sport: str) -> float:
    """Framing style from the sport profile (cycle 11; surfing 0.16, every other profile 0.18 as before)."""
    from pipeline.sport_profiles import profile_for
    return profile_for(sport).framing_subject_height_ratio


def decide_framing(
    event: dict[str, Any],
    *,
    sport: str = "",
    source_info: dict[str, Any] | None = None,
) -> FramingDecision:
    """Return a deterministic contain-or-emergency-crop decision.

    ``source_info`` is accepted for call-site symmetry and future diagnostics;
    crop permission is intentionally based on measured per-event CV evidence.
    The result is later checked against the complete bound-track trajectory before
    a fixed crop is rendered.
    """
    del source_info
    if event.get("perception_evidence_status") != "tracker_sidecar":
        raise RuntimeError("Framing requires tracker_sidecar evidence")
    if event.get("track_id") is None:
        raise RuntimeError("Framing requires a stable track_id")

    crop_x, crop_y, height_ratio, area_ratio, _, _ = _bbox_metrics(event)
    confidence = _number(event.get("perception_confidence"))
    visible_ratio = _number(event.get("visible_ratio"), 1.0)
    track_count = max(1, _visible_track_count(event))

    reasons: list[str] = []
    if height_ratio < SMALL_ATHLETE_HEIGHT_RATIO or area_ratio < SMALL_ATHLETE_AREA_RATIO:
        reasons.append("athlete_unreadably_small")
    if crop_x < EDGE_MARGIN or crop_x > 1.0 - EDGE_MARGIN or visible_ratio < 0.80:
        reasons.append("athlete_near_or_beyond_safe_edge")
    if track_count > 1 and area_ratio < AMBIGUOUS_ATHLETE_AREA_RATIO:
        reasons.append("multiple_tracks_with_small_primary_athlete")

    if not reasons:
        return FramingDecision(
            mode="contain",
            reason="full_frame_readable",
            zoom=1.0,
            crop_x=crop_x,
            crop_y=crop_y,
            confidence=confidence,
            visible_ratio=visible_ratio,
            athlete_height_ratio=height_ratio,
            athlete_area_ratio=area_ratio,
            visible_track_count=track_count,
        )

    # Weak single-frame crop evidence is not a reason to discard the event.
    # The complete bound trajectory is checked before rendering; if it is not
    # reliable enough for a crop, preserve the full source frame instead.

    desired_height_ratio = _profile_height_ratio(sport)
    zoom = max(1.0, min(MAX_EMERGENCY_ZOOM, desired_height_ratio / max(height_ratio, 0.001)))
    return FramingDecision(
        mode="tracked_crop",
        reason="+".join(reasons),
        zoom=round(zoom, 3),
        crop_x=crop_x,
        crop_y=crop_y,
        confidence=confidence,
        visible_ratio=visible_ratio,
        athlete_height_ratio=height_ratio,
        athlete_area_ratio=area_ratio,
        visible_track_count=track_count,
    )


def _event_window(event: dict[str, Any]) -> tuple[float, float]:
    start = _number(event.get("start"))
    end = _number(event.get("end"), start)
    return min(start, end), max(start, end)


def _base_crop_ratios(frame_width: float, frame_height: float) -> tuple[float, float]:
    base_crop_h = frame_height
    base_crop_w = frame_height * 9.0 / 16.0
    if base_crop_w > frame_width:
        base_crop_w = frame_width
        base_crop_h = frame_width * 16.0 / 9.0
    return base_crop_w / frame_width, base_crop_h / frame_height


def _track_trajectory(video_path: str, event: dict[str, Any]) -> list[dict[str, float]]:
    """Return normalized samples for the event's explicitly selected track."""
    from pipeline.perception.runtime import load_sidecar_detections

    selected_track = str(event.get("track_id") or "").strip()
    if not selected_track:
        return []
    start, end = _event_window(event)
    samples: list[dict[str, float]] = []
    try:
        detections = load_sidecar_detections(video_path)
    except Exception as exc:
        logger.warning("Could not load track trajectory for %s: %s", video_path, exc)
        return []

    # A rescued moment whose subject the tracker restarted under new ids carries them, in order, as
    # continuation_track_ids (pipeline.missed_moment_rescue.extend_end_on_track); each is followed only after the
    # previous id was last seen, so the crop keeps panning with the subject instead of holding the lost box.
    refinement = event.get("window_refinement") if isinstance(event.get("window_refinement"), dict) else {}
    kept_end = refinement.get("end_kept_for_track")
    chain = [selected_track] + [str(t) for t in (event.get("continuation_track_ids") or []) if str(t).strip()]
    if kept_end and str(kept_end) not in chain:
        chain.append(str(kept_end))
    # The same change of id before the target's own track starts: followed only until the target is first seen.
    lead_track = str(refinement.get("start_kept_for_track") or "")
    own_first = min((float(d.time_sec) for d in detections
                     if str(d.tracker_id) == selected_track and start <= d.time_sec <= end), default=None)
    last_seen: dict[str, float] = {}
    for detection in detections:
        tid = str(detection.tracker_id)
        if tid in chain and start <= detection.time_sec <= end:
            last_seen[tid] = max(last_seen.get(tid, float("-inf")), float(detection.time_sec))
    after = {chain[0]: float("-inf")}
    for prev, nxt in zip(chain, chain[1:]):
        after[nxt] = last_seen.get(prev, after.get(prev, float("-inf")))
    for detection in detections:
        tid = str(detection.tracker_id)
        if not start <= detection.time_sec <= end:
            continue
        leading = bool(lead_track) and tid == lead_track and own_first is not None \
            and float(detection.time_sec) < own_first
        if tid not in after and not leading:
            continue
        if not leading and tid != selected_track and float(detection.time_sec) <= after[tid]:
            continue
        frame_w = float(detection.frame_width)
        frame_h = float(detection.frame_height)
        x1, y1, x2, y2 = detection.xyxy
        samples.append({
            "time_sec": float(detection.time_sec),
            "frame_width": frame_w,
            "frame_height": frame_h,
            "x1": x1 / frame_w,
            "y1": y1 / frame_h,
            "x2": x2 / frame_w,
            "y2": y2 / frame_h,
            "center_x": ((x1 + x2) / 2.0) / frame_w,
            "center_y": ((y1 + y2) / 2.0) / frame_h,
            "confidence": _number(detection.confidence),
            "visible_ratio": _number(detection.visible_ratio),
        })
    return _with_observed_points(samples, refinement.get("observed_points"), start, end)


def _with_observed_points(samples: list[dict[str, float]], points: Any, start: float, end: float) -> list[dict[str, float]]:
    """Add where the athlete was seen before the tracker knew them (pipeline.observed_onset), so the crop follows them
    from the first frame. A point has no box of its own: it takes the size of the tracker's nearest one."""
    own = sorted(samples, key=lambda item: item["time_sec"])
    if not own or not isinstance(points, list):
        return samples
    added = []
    for t, x, y in points:
        if not start - 0.5 <= t <= end:
            continue
        near = min(own, key=lambda item: abs(item["time_sec"] - t))
        if abs(near["time_sec"] - t) <= 0.3:
            continue
        half_w, half_h = (near["x2"] - near["x1"]) / 2, (near["y2"] - near["y1"]) / 2
        added.append({**near, "time_sec": float(t), "center_x": x, "center_y": y, "x1": x - half_w, "x2": x + half_w,
                      "y1": y - half_h, "y2": y + half_h, "observed": True})
    return sorted([*samples, *added], key=lambda item: item["time_sec"]) if added else samples


def _unseen_edge_sec(samples: list[dict[str, float]], start: float, end: float) -> float:
    """Longest stretch at either end of the clip in which nothing says where the athlete is."""
    times = [item["time_sec"] for item in samples]
    return max(min(times) - start, end - max(times))


def follow_enabled() -> bool:
    return os.getenv("SPORTREEL_FOLLOW_CROP", "1").strip().lower() not in {"0", "false", "no", "off"}


def _interp(points: list[tuple[float, float]], t: float) -> float:
    """Piecewise-linear value at t, holding the first/last value outside the sampled range."""
    if t <= points[0][0]:
        return points[0][1]
    for (t0, v0), (t1, v1) in zip(points, points[1:]):
        if t <= t1:
            return v0 + (v1 - v0) * ((t - t0) / (t1 - t0) if t1 > t0 else 0.0)
    return points[-1][1]


def build_follow_path(
    samples: list[dict[str, float]],
    start: float,
    end: float,
    zoom: float,
) -> tuple[tuple[tuple[float, float, float], ...], float] | None:
    """Smoothed crop-window keyframes that keep the bound athlete in a 9:16 window.

    Returns ((time, left_px, top_px), ...) and the share of samples the window actually contains, or None
    when the track is too sparse (a gap > FOLLOW_MAX_GAP_SEC) to pan on without guessing.
    """
    good = sorted(samples, key=lambda item: item["time_sec"])
    if len(good) < FOLLOW_MIN_SAMPLES:
        return None
    if any(b["time_sec"] - a["time_sec"] > FOLLOW_MAX_GAP_SEC for a, b in zip(good, good[1:])):
        return None
    if _unseen_edge_sec(good, start, end) > FOLLOW_MAX_GAP_SEC:
        return None     # 0224: the crop stood still for 7 s where the athlete was not
    frame_w, frame_h = good[0]["frame_width"], good[0]["frame_height"]
    base_w_ratio, base_h_ratio = _base_crop_ratios(frame_w, frame_h)
    crop_w, crop_h = base_w_ratio * frame_w / zoom, base_h_ratio * frame_h / zoom
    xs = [(item["time_sec"], item["center_x"] * frame_w) for item in good]
    ys = [(item["time_sec"], item["center_y"] * frame_h) for item in good]

    def smoothed(series: list[tuple[float, float]], t: float) -> float:
        half = FOLLOW_SMOOTH_SEC / 2.0
        taps = [_interp(series, t + offset) for offset in (-half, -half / 2, 0.0, half / 2, half)]
        return sum(taps) / len(taps)

    duration = max(end - start, 0.1)
    count = max(2, min(FOLLOW_MAX_KEYFRAMES, int(duration / 0.5) + 1))
    keyframes: list[tuple[float, float, float]] = []
    for index in range(count):
        t = start + duration * index / (count - 1)
        left = max(0.0, min(frame_w - crop_w, smoothed(xs, t) - crop_w / 2.0))
        top = max(0.0, min(frame_h - crop_h, smoothed(ys, t) - crop_h / 2.0))
        keyframes.append((round(t, 3), round(left, 1), round(top, 1)))

    lefts = [(t, left) for t, left, _ in keyframes]
    tops = [(t, top) for t, _, top in keyframes]
    inside = 0
    for item in good:
        left, top = _interp(lefts, item["time_sec"]), _interp(tops, item["time_sec"])
        cx, cy = item["center_x"] * frame_w, item["center_y"] * frame_h
        if left <= cx <= left + crop_w and top <= cy <= top + crop_h:
            inside += 1
    return tuple(keyframes), inside / len(good)


def follow_expression(keyframes: tuple[tuple[float, float, float], ...], index: int, origin: float) -> str:
    """ffmpeg crop expression (in the clip's own time t) interpolating keyframe column `index` (1=x, 2=y)."""
    points = [(round(frame[0] - origin, 3), frame[index]) for frame in keyframes]
    expression = f"{points[-1][1]:g}"
    for (t0, v0), (t1, v1) in reversed(list(zip(points, points[1:]))):
        span = max(t1 - t0, 1e-3)
        expression = f"if(lt(t\\,{t1:g})\\,{v0:g}+({v1 - v0:g})*(t-({t0:g}))/{span:g}\\,{expression})"
    return expression


def _follow_decision(
    decision: FramingDecision,
    samples: list[dict[str, float]],
    start: float,
    end: float,
    sport: str,
) -> FramingDecision | None:
    if not follow_enabled():
        return None
    reliable = [
        sample for sample in samples
        if sample["confidence"] >= MIN_TRACK_CONFIDENCE and sample["visible_ratio"] >= MIN_VISIBLE_RATIO
    ]
    if len(reliable) < FOLLOW_MIN_SAMPLES:
        return None
    if len({round(sample["frame_width"], 3) for sample in reliable}) != 1 or len({round(sample["frame_height"], 3) for sample in reliable}) != 1:
        return None
    height_ratio = float(median(sample["y2"] - sample["y1"] for sample in reliable))
    desired = _profile_height_ratio(sport)
    zoom = round(max(1.0, min(MAX_FOLLOW_ZOOM, desired / max(height_ratio, 0.001))), 3)
    built = build_follow_path(reliable, start, end, zoom)
    if built is None:
        return None
    path, inside_ratio = built
    if inside_ratio < FOLLOW_MIN_INSIDE_RATIO:
        return None
    return replace(
        decision,
        mode="follow_crop",
        reason=f"{decision.reason}+following_bound_track",
        zoom=zoom,
        crop_x=float(median(sample["center_x"] for sample in reliable)),
        crop_y=float(median(sample["center_y"] for sample in reliable)),
        athlete_height_ratio=height_ratio,
        path=path,
        frame_width=reliable[0]["frame_width"],
        frame_height=reliable[0]["frame_height"],
    )


def _resolve_track_safe_decision(
    video_path: str,
    event: dict[str, Any],
    decision: FramingDecision,
) -> FramingDecision:
    """Pick the framing the bound track actually supports.

    A fixed crop is used when the whole trajectory fits one window. Otherwise, with a dense and reliable
    track, a follow_crop pans a 9:16 window with the athlete. Without that evidence the full frame is
    preserved (contain) rather than pretending a crop is tracked.
    """
    start_end = _event_window(event)
    sport = str(event.get("sport") or "")
    if decision.mode != "tracked_crop":
        if decision.mode == "contain" and follow_enabled():
            samples = _track_trajectory(video_path, event)
            followed = _follow_decision(decision, samples, start_end[0], start_end[1], sport) if samples else None
            if followed is not None:
                return followed
        return decision

    samples = _track_trajectory(video_path, event)
    if len(samples) < MIN_TRAJECTORY_SAMPLES:
        return replace(
            decision,
            mode="contain",
            reason=f"{decision.reason}+insufficient_track_trajectory_use_contain",
            zoom=1.0,
        )
    if _unseen_edge_sec(samples, *start_end) > FOLLOW_MAX_GAP_SEC:
        return replace(decision, mode="contain", zoom=1.0,
                       reason=f"{decision.reason}+athlete_position_unknown_at_clip_edge_use_contain")

    reliable_samples = [
        sample
        for sample in samples
        if sample["confidence"] >= MIN_TRACK_CONFIDENCE
        and sample["visible_ratio"] >= MIN_VISIBLE_RATIO
    ]
    if len(reliable_samples) < len(samples):
        followed = _follow_decision(decision, samples, start_end[0], start_end[1], sport)
        if followed is not None:
            return followed
        # PQ-38 (EVD-13-004): When >=75% of trajectory samples (>=3) are reliable, evaluate the safe fixed crop
        # against the reliable trajectory instead of collapsing to full-frame zoom=1.0 contain on a brief foam dip.
        if len(reliable_samples) >= max(3, int(len(samples) * 0.75)):
            samples = reliable_samples
        else:
            return replace(
                decision,
                mode="contain",
                reason=f"{decision.reason}+unreliable_track_trajectory_use_contain",
                zoom=1.0,
            )

    frame_widths = {round(sample["frame_width"], 3) for sample in samples}
    frame_heights = {round(sample["frame_height"], 3) for sample in samples}
    if len(frame_widths) != 1 or len(frame_heights) != 1:
        return replace(
            decision,
            mode="contain",
            reason=f"{decision.reason}+inconsistent_track_geometry_use_contain",
            zoom=1.0,
        )

    center_x = float(median(sample["center_x"] for sample in samples))
    center_y = float(median(sample["center_y"] for sample in samples))
    base_w_ratio, base_h_ratio = _base_crop_ratios(
        samples[0]["frame_width"],
        samples[0]["frame_height"],
    )
    crop_w_ratio = base_w_ratio / decision.zoom
    crop_h_ratio = base_h_ratio / decision.zoom
    left = max(0.0, min(1.0 - crop_w_ratio, center_x - crop_w_ratio / 2.0))
    top = max(0.0, min(1.0 - crop_h_ratio, center_y - crop_h_ratio / 2.0))
    right = left + crop_w_ratio
    bottom = top + crop_h_ratio
    padding = TRACK_CROP_PADDING_RATIO

    trajectory_fits = all(
        sample["x1"] >= left + padding
        and sample["x2"] <= right - padding
        and sample["y1"] >= top + padding
        and sample["y2"] <= bottom - padding
        for sample in samples
    )
    if not trajectory_fits:
        followed = _follow_decision(decision, samples, start_end[0], start_end[1], sport)
        if followed is not None:
            return followed
        return replace(
            decision,
            mode="contain",
            reason=f"{decision.reason}+track_motion_requires_contain",
            zoom=1.0,
            crop_x=center_x,
            crop_y=center_y,
        )

    return replace(
        decision,
        reason=f"{decision.reason}+stable_track_trajectory",
        crop_x=center_x,
        crop_y=center_y,
    )


def _decision_log_path() -> Path:
    root = Path(os.getenv("TMP_DIR", "/tmp/dtor")) / "pipeline-debug"
    root.mkdir(parents=True, exist_ok=True)
    return root / "framing_decisions.jsonl"


def _record_decision(video_path: str, event: dict[str, Any], decision: FramingDecision) -> None:
    payload = {
        "source_video": Path(video_path).name,
        "event_id": event.get("event_id") or event.get("id"),
        "event_type": event.get("type"),
        "sport": event.get("sport"),
        **{k: v for k, v in asdict(decision).items() if k != "path"},
        "path_keyframes": len(decision.path),
    }
    with _DECISION_LOCK:
        with _decision_log_path().open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(payload, ensure_ascii=False) + "\n")


def _export_edl_clip(video_path: str, event: dict[str, Any], decision: FramingDecision, clip: str) -> None:
    """Additive, opt-in (SPORTREEL_EXPORT_EDL=1) record of how this clip was rendered. Never alters rendering."""
    from pipeline import edl_export

    if not edl_export.enabled():
        return
    from pipeline.stages import editor

    clamped = editor._clamp(event["start"], event["end"], video_path)
    if clamped is not None:
        edl_export.record_clip(clip, video_path, event, decision, clamped[0], clamped[1],
                               OUTPUT_WIDTH, OUTPUT_HEIGHT, OUTPUT_FPS)


# Positional order of pipeline.stages.editor.compile_reel (the unwrapped function).
_COMPILE_REEL_PARAMS = ("clip_paths", "logo_path", "output_path", "sport", "athlete_label", "music_path",
                        "transitions", "style", "fps")


def _compile_reel_arguments(args: list[Any], kwargs: dict[str, Any]) -> dict[str, Any]:
    values = dict(zip(_COMPILE_REEL_PARAMS, args))
    values.update(kwargs)
    return values


def _export_edl_reel(original_compile_reel: Any, args: list[Any], kwargs: dict[str, Any]) -> None:
    from pipeline import edl_export

    if not edl_export.enabled():
        return
    del original_compile_reel  # it is usually a (*args, **kwargs) wrapper (silent output policy): its signature
    # carries no parameter names, so binding to it never yields clip_paths (every reel EDL was skipped in run 162).
    try:
        values = _compile_reel_arguments(args, kwargs)
        edl_export.write_reel_edl(values["clip_paths"], values["output_path"], values.get("transitions"),
                                  OUTPUT_FPS, OUTPUT_WIDTH, OUTPUT_HEIGHT)
    except Exception as exc:  # noqa: BLE001
        logger.warning("EDL reel export skipped: %s", exc)


def _even(value: float, minimum: int = 2) -> int:
    result = max(minimum, int(round(value)))
    return result if result % 2 == 0 else result - 1


def _clip_filter_graph(
    event: dict[str, Any],
    start: float,
    decision: FramingDecision,
    *,
    src: str = "0:v",
    out: str = "out",
    tag: str = "",
) -> str:
    """The framing filter graph for one clip, from input stream ``[src]`` to ``[out]``.

    Shared by the per-clip encode (``_render_clip``) and single-pass compile (``expand_single_pass``), so
    both paths frame a clip identically. ``tag`` makes internal labels unique inside a combined graph.
    """
    if decision.mode == "contain":
        filter_complex = (
            f"[{src}]split[bg_in{tag}][fg_in{tag}];"
            # The backdrop is blurred anyway, so blur a 1/8-scale copy (sigma 30/8) and scale it back up:
            # visually the same, but the single-threaded 4K gaussian blur no longer gates the encoder.
            f"[bg_in{tag}]scale={OUTPUT_WIDTH // _BG_DOWNSCALE}:{OUTPUT_HEIGHT // _BG_DOWNSCALE}:"
            "force_original_aspect_ratio=increase:flags=bilinear,"
            f"crop={OUTPUT_WIDTH // _BG_DOWNSCALE}:{OUTPUT_HEIGHT // _BG_DOWNSCALE},"
            f"gblur=sigma={30 / _BG_DOWNSCALE:g}:steps=2,"
            f"scale={OUTPUT_WIDTH}:{OUTPUT_HEIGHT}:flags=bicubic[bg{tag}];"
            f"[fg_in{tag}]scale={OUTPUT_WIDTH}:{OUTPUT_HEIGHT}:"
            f"force_original_aspect_ratio=decrease:flags=lanczos[fg{tag}];"
            f"[bg{tag}][fg{tag}]overlay=(W-w)/2:(H-h)/2,format=yuv420p[{out}]"
        )
    elif decision.mode == "follow_crop" and decision.path:
        frame_w, frame_h = decision.frame_width, decision.frame_height
        base_w_ratio, base_h_ratio = _base_crop_ratios(frame_w, frame_h)
        crop_w = _even(base_w_ratio * frame_w / decision.zoom)
        crop_h = _even(base_h_ratio * frame_h / decision.zoom)
        x_expr = follow_expression(decision.path, 1, start)
        y_expr = follow_expression(decision.path, 2, start)
        filter_complex = (
            f"[{src}]crop={crop_w}:{crop_h}:x='{x_expr}':y='{y_expr}':exact=1,"
            f"scale={OUTPUT_WIDTH}:{OUTPUT_HEIGHT}:flags=lanczos,"
            f"format=yuv420p[{out}]"
        )
    else:
        frame_w = _number(event.get("perception_frame_width") or event.get("frame_width"))
        frame_h = _number(event.get("perception_frame_height") or event.get("frame_height"))
        base_crop_h = frame_h
        base_crop_w = frame_h * 9.0 / 16.0
        if base_crop_w > frame_w:
            base_crop_w = frame_w
            base_crop_h = frame_w * 16.0 / 9.0
        crop_w = _even(base_crop_w / decision.zoom)
        crop_h = _even(base_crop_h / decision.zoom)
        center_x = decision.crop_x * frame_w
        center_y = decision.crop_y * frame_h
        x = max(0, min(_even(frame_w - crop_w, 0), int(round(center_x - crop_w / 2))))
        y = max(0, min(_even(frame_h - crop_h, 0), int(round(center_y - crop_h / 2))))
        filter_complex = (
            f"[{src}]crop={crop_w}:{crop_h}:{x}:{y},"
            f"scale={OUTPUT_WIDTH}:{OUTPUT_HEIGHT}:flags=lanczos,"
            f"format=yuv420p[{out}]"
        )
    return filter_complex


def _render_clip(
    video_path: str,
    event: dict[str, Any],
    index: int,
    decision: FramingDecision,
    *,
    defer: bool = False,
) -> str | None:
    """Render one clip file; with ``defer`` (production cut path, single pass) return a render spec instead."""
    from pipeline.stages import editor

    clamped = editor._clamp(event["start"], event["end"], video_path)
    if clamped is None:
        return None
    start, end = clamped
    duration = max(0.0, end - start)
    if duration <= 0:
        return None

    filter_complex = _clip_filter_graph(event, start, decision)

    os.makedirs(os.getenv("TMP_DIR", "/tmp/dtor"), exist_ok=True)
    out = os.path.join(
        os.getenv("TMP_DIR", "/tmp/dtor"),
        f"{Path(video_path).stem}_clip{index:02d}.mp4",
    )
    if defer:
        return _defer_clip(out, video_path, event, index, decision, start, duration)
    return _encode_clip(out, video_path, start, duration, filter_complex)


def _encode_clip(out: str, video_path: str, start: float, duration: float, filter_complex: str) -> str | None:
    """Per-clip encode (the pre-single-pass path; still used as the single-pass fallback)."""
    command = [
        "ffmpeg", "-y",
        "-ss", str(start),
        "-t", str(duration),
        "-i", video_path,
        "-filter_complex", filter_complex,
        "-map", "[out]",
        "-an",
        "-c:v", "libx264",
        "-profile:v", "high",
        "-crf", "12",
        "-preset", RENDER_X264_PRESET,
        "-maxrate", "45M",
        "-bufsize", "90M",
        "-r", str(OUTPUT_FPS),
        "-g", str(OUTPUT_FPS * 2),
        "-pix_fmt", "yuv420p",
        "-colorspace", "bt709",
        "-color_primaries", "bt709",
        "-color_trc", "bt709",
        "-x264-params", "colorprim=bt709:transfer=bt709:colormatrix=bt709",
        "-movflags", "+faststart",
        out,
    ]
    try:
        completed = subprocess.run(command, capture_output=True, text=True, timeout=900)
    except (OSError, subprocess.TimeoutExpired) as exc:
        logger.error("4K framing render failed for %s: %s", video_path, exc)
        render_failures.note(None, str(exc))
        return None
    if completed.returncode != 0:
        logger.error("4K framing render failed: %s", completed.stderr[-1500:])
        render_failures.note(completed.returncode, completed.stderr)
        try:
            os.remove(out)
        except OSError:
            pass
        return None
    return out


# ---------------------------------------------------------------- single-pass rendering
# Each clip used to be a full lossy 4K x264 encode (CRF 12, capped at 45 Mb/s) that compile_reel then decoded
# and encoded AGAIN (CRF 14). With single pass, a clip is a render spec ("virtual clip") and compile_reel's one
# ffmpeg run reads the sources directly: one decode of each source window, one lossy encode per reel.
# Measured on a 3-clip 4K vertical reel (4 vCPU): 112 s -> 68 s, SSIM vs a lossless render 0.833 -> 0.840 at a
# third of the file size (same 45 Mb/s cap the intermediate clips had). See
# docs/evidence/run-42474968394-failure-and-runtime.md.
_SINGLE_PASS_ENV = "SPORTREEL_SINGLE_PASS_RENDER"
_SINGLE_PASS_RATE_CAP = ["-maxrate", "45M", "-bufsize", "90M"]
_VIRTUAL_CLIPS: dict[str, dict[str, Any]] = {}
_VIRTUAL_LOCK = threading.Lock()


def single_pass_enabled() -> bool:
    """Single pass needs no per-clip file; per-clip QA (QA_CROP_CHECK) inspects real clip files, so it opts out."""
    if os.getenv(_SINGLE_PASS_ENV, "1").strip().lower() in {"0", "false", "no", "off"}:
        return False
    try:
        import config

        if bool(getattr(config, "QA_CROP_CHECK", False)):
            return False
    except Exception:
        pass
    return True


def _virtual_frames(duration: float) -> int:
    return max(1, int(round(duration * OUTPUT_FPS)))


def _defer_clip(out: str, video_path: str, event: dict[str, Any], index: int, decision: FramingDecision,
                start: float, duration: float) -> str:
    frames = _virtual_frames(duration)
    with _VIRTUAL_LOCK:
        _VIRTUAL_CLIPS[os.path.abspath(out)] = {
            "source": video_path,
            "event": dict(event),
            "index": index,
            "decision": decision,
            "start": float(start),
            "duration": float(duration),
            "frames": frames,
        }
    return out


def virtual_clip(path: str) -> dict[str, Any] | None:
    with _VIRTUAL_LOCK:
        return _VIRTUAL_CLIPS.get(os.path.abspath(str(path)))


def _forget_virtual_clips(paths: list[str]) -> None:
    with _VIRTUAL_LOCK:
        for path in paths or []:
            _VIRTUAL_CLIPS.pop(os.path.abspath(str(path)), None)


def virtual_duration(path: str) -> float | None:
    """Exact duration of a deferred clip: the graph emits exactly ``frames`` frames at OUTPUT_FPS."""
    spec = virtual_clip(path)
    return None if spec is None else spec["frames"] / float(OUTPUT_FPS)


def expand_single_pass(cmd: list[str]) -> list[str]:
    """Rewrite a compile_reel command whose clip inputs are virtual into one pass over the sources.

    Input k ``-i <virtual clip>`` becomes ``-ss start -t dur -i <source>`` (input count and order unchanged,
    so the logo/music indices in compile's graph stay valid), the clip's framing graph is prepended, and every
    ``[k:v]`` reference in compile's graph is pointed at that clip's output. Each clip is forced to exactly
    ``frames`` frames at OUTPUT_FPS (fps + tpad clone + trim), matching the duration the timeline was built on.
    """
    if "-filter_complex" not in cmd:
        return cmd
    out_cmd: list[str] = []
    clip_graphs: list[str] = []
    virtual_inputs: dict[int, str] = {}
    input_index = 0
    i = 0
    while i < len(cmd):
        token = cmd[i]
        if token == "-i" and i + 1 < len(cmd):
            spec = virtual_clip(cmd[i + 1])
            if spec is not None:
                label = f"vclip{input_index}"
                out_cmd += ["-ss", str(spec["start"]), "-t", str(spec["duration"]), "-i", spec["source"]]
                graph = _clip_filter_graph(spec["event"], spec["start"], spec["decision"],
                                           src=f"{input_index}:v", out=f"{label}raw", tag=str(input_index))
                clip_graphs.append(
                    f"{graph};[{label}raw]fps={OUTPUT_FPS},tpad=stop_mode=clone:stop_duration=2,"
                    f"trim=end_frame={spec['frames']},setpts=PTS-STARTPTS[{label}]"
                )
                virtual_inputs[input_index] = label
            else:
                out_cmd += [token, cmd[i + 1]]
            input_index += 1
            i += 2
            continue
        out_cmd.append(token)
        i += 1
    if not virtual_inputs:
        return cmd
    fc_at = out_cmd.index("-filter_complex") + 1
    graph = out_cmd[fc_at]
    for k, label in virtual_inputs.items():
        graph = graph.replace(f"[{k}:v]", f"[{label}]")
    out_cmd[fc_at] = ";".join(clip_graphs + [graph])
    if "-maxrate" not in out_cmd and "-crf" in out_cmd:
        at = out_cmd.index("-crf")
        out_cmd[at:at] = list(_SINGLE_PASS_RATE_CAP)
    return _with_qa_proxy_output(out_cmd)


def qa_proxy_path_for(reel_path: str) -> str:
    """Same path ``analyzer._make_qa_proxy`` writes to."""
    return os.path.join(os.getenv("TMP_DIR", "/tmp/dtor"), f"qa_proxy_{Path(reel_path).stem}.mp4")


def _qa_proxy_enabled() -> bool:
    return os.getenv("QA_PROXY", "1").strip().lower() not in {"0", "false", "no", "off"} and OUTPUT_HEIGHT > 1920


def _with_qa_proxy_output(cmd: list[str]) -> list[str]:
    """Also write the 1080x1920 QA proxy from the same pass (``analyzer._make_qa_proxy`` settings).

    Before, QA decoded the finished 4K reel again to make this proxy while the next reel was rendering.
    """
    if not _qa_proxy_enabled() or "-map" not in cmd:
        return cmd
    map_at = cmd.index("-map") + 1
    label = cmd[map_at]
    if not (label.startswith("[") and label.endswith("]")):
        return cmd
    reel_path = cmd[-1]
    base = label[1:-1]
    fc_at = cmd.index("-filter_complex") + 1
    out = list(cmd)
    out[fc_at] = (f"{cmd[fc_at]};[{base}]split=2[{base}_reel][{base}_qa];"
                  f"[{base}_qa]scale=-2:1920,format=yuv420p[{base}_qaproxy]")
    out[map_at] = f"[{base}_reel]"
    out += ["-map", f"[{base}_qaproxy]", "-an", "-c:v", "libx264", "-preset", "veryfast", "-crf", "24",
            "-pix_fmt", "yuv420p", qa_proxy_path_for(reel_path)]
    return out


def premade_qa_proxy(reel_path: str) -> str | None:
    """The QA proxy written by the single pass for exactly this reel file, else None."""
    proxy = qa_proxy_path_for(reel_path)
    marker = proxy + ".premade.json"
    try:
        with open(marker, encoding="utf-8") as handle:
            recorded = json.load(handle)
        st = os.stat(reel_path)
        if recorded != {"reel": os.path.abspath(reel_path), "size": st.st_size, "mtime_ns": st.st_mtime_ns}:
            return None
        return proxy if os.path.getsize(proxy) > 0 else None
    except (OSError, ValueError):
        return None


def _mark_qa_proxy(reel_path: str) -> None:
    proxy = qa_proxy_path_for(reel_path)
    if not os.path.exists(proxy) or not os.path.exists(reel_path):
        return
    st = os.stat(reel_path)
    with open(proxy + ".premade.json", "w", encoding="utf-8") as handle:
        json.dump({"reel": os.path.abspath(reel_path), "size": st.st_size, "mtime_ns": st.st_mtime_ns}, handle)


def materialize_virtual_clips(paths: list[str]) -> list[str] | None:
    """Fallback: encode each deferred clip to a real file (the pre-single-pass path). None if any fails."""
    real: list[str] = []
    for path in paths:
        spec = virtual_clip(path)
        if spec is None:
            real.append(path)
            continue
        graph = _clip_filter_graph(spec["event"], spec["start"], spec["decision"])
        clip = _encode_clip(path, spec["source"], spec["start"], spec["duration"], graph)
        if clip is None:
            return None
        real.append(clip)
    _forget_virtual_clips(paths)
    return real


def quality_output_issues(specs: dict[str, Any], base_issues: list[str]) -> list[str]:
    issues = list(base_issues)
    try:
        width = int(specs.get("width") or 0)
        height = int(specs.get("height") or 0)
    except (TypeError, ValueError):
        width, height = 0, 0
    fps = _number(specs.get("fps"))
    if (width, height) != (OUTPUT_WIDTH, OUTPUT_HEIGHT):
        issues.append("resolution_not_4k_vertical")
    if abs(fps - OUTPUT_FPS) > 0.1:
        issues.append("frame_rate_not_30fps")
    return list(dict.fromkeys(issues))


def install() -> None:
    """Install quality-first framing and the 4K/30 publishability gate."""
    global _INSTALLED
    if _INSTALLED:
        return

    from integrations import ffmpeg as ffmpeg_helpers
    from pipeline import publishable_reel_policy
    from pipeline import silent_output_policy
    from pipeline.stages import editor

    editor.REEL_W = OUTPUT_WIDTH
    editor.REEL_H = OUTPUT_HEIGHT
    editor.CLIP_CRF = "12"
    editor.REEL_CRF = "14"
    editor.X264_PRESET = RENDER_X264_PRESET

    original_cut_clip = editor.cut_clip
    original_compile_reel = editor.compile_reel
    original_get_duration = editor._get_duration
    original_specs = ffmpeg_helpers.get_reel_specs
    original_issues = publishable_reel_policy.social_ready_issues

    def quality_cut_clip(
        video_path: str,
        event: dict[str, Any],
        index: int,
        slowmo: bool = False,
        sport: str = "",
        source_info: dict[str, Any] | None = None,
        session_peak: int = 10,
        target_fps: int | None = None,
    ) -> str | None:
        del slowmo, session_peak, target_fps
        decision = decide_framing(event, sport=sport, source_info=source_info)
        decision = _resolve_track_safe_decision(video_path, event, decision)
        _record_decision(video_path, {**event, "sport": sport}, decision)
        clip = _render_clip(video_path, event, index, decision, defer=single_pass_enabled())
        if clip:
            _export_edl_clip(video_path, event, decision, clip)
        return clip

    def compile_4k_30(*args, **kwargs):
        mutable_args = list(args)
        if len(mutable_args) > 8:
            mutable_args[8] = OUTPUT_FPS
        else:
            kwargs["fps"] = OUTPUT_FPS
        clip_paths = list(_compile_reel_arguments(mutable_args, kwargs).get("clip_paths") or [])
        try:
            result = original_compile_reel(*mutable_args, **kwargs)
            if not result and any(virtual_clip(p) for p in clip_paths):
                # A single-pass failure must never cost the reel: render the clips the old way and retry once.
                logger.warning("Single-pass compile failed; falling back to per-clip encode for %d clip(s)", len(clip_paths))
                real = materialize_virtual_clips(clip_paths)
                if real is not None:
                    if "clip_paths" in kwargs:
                        kwargs["clip_paths"] = real
                    else:
                        mutable_args[0] = real
                    result = original_compile_reel(*mutable_args, **kwargs)
            if result:
                _export_edl_reel(original_compile_reel, mutable_args, kwargs)
                try:
                    _mark_qa_proxy(str(result))
                except OSError:
                    pass
            return result
        finally:
            _forget_virtual_clips(clip_paths)

    def duration_with_virtual_clips(path: str) -> float:
        virtual = virtual_duration(path)
        return virtual if virtual is not None else original_get_duration(path)

    def specs_with_fps(path: str) -> dict[str, Any]:
        specs = original_specs(path)
        return {**specs, "fps": ffmpeg_helpers.get_source_fps(path)}

    def publishable_issues(specs: dict[str, Any]) -> list[str]:
        return quality_output_issues(specs, original_issues(specs))

    editor.cut_clip = quality_cut_clip
    editor.compile_reel = compile_4k_30
    editor._get_duration = duration_with_virtual_clips
    editor._finalize_compile_command = expand_single_pass
    ffmpeg_helpers.get_reel_specs = specs_with_fps
    publishable_reel_policy.social_ready_issues = publishable_issues
    silent_output_policy.silent_social_ready_issues = publishable_issues
    setattr(editor, "_sportreel_quality_first_framing_installed", True)
    setattr(editor, "_sportreel_original_cut_clip_before_quality_first", original_cut_clip)
    _INSTALLED = True


__all__ = [
    "FramingDecision",
    "OUTPUT_WIDTH",
    "OUTPUT_HEIGHT",
    "OUTPUT_FPS",
    "decide_framing",
    "install",
    "quality_output_issues",
]
