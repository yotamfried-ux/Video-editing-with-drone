"""Core: look at the seconds in which the tracker does not know the athlete yet.

Two faults have this one cause. The analyzer watches about one frame per second of a small proxy and often reports the
start of a ride that was running from the first recorded frame as 1.5-3.5 s. And a small athlete can ride for seconds
before the detector finds them (0224: 7.3 s), while the vertical crop stands still where they are not.

So a few dense frames of the original recording, from before the reported start to the first detection, are shown to
the model. For each it says what the athlete does and where they are. The start only ever moves EARLIER, only over an
unbroken run of frames in which the athlete performs the action or its direct build-up and their position is known,
and only when they are recognised at the reported start too. The positions guide the crop (quality_preserving_framing)
and are used only when they agree with the tracker on the frames it does know.

The end is checked the same way in one case: the analyzer says the action went on and the window was cut because the
tracker lost the athlete before that (0203: 1.9 s of the ride, 0217: 2.8 s). It only ever moves LATER, and never past
the end the analyzer reported.
"""
from __future__ import annotations

import json
import logging
import math
import os
import subprocess
import tempfile
from typing import Any, Callable

logger = logging.getLogger(__name__)

STEP_SEC = 0.5
TAIL_ANCHOR_SEC = 2.0     # the cut is up to a second past the last detection: show some frames before that too
ANCHOR_SEC = 1.0          # this much of the reported action is shown as the reference
MIN_LEAD_SEC = 0.75       # less than two frames before the start is not worth a question
MAX_FRAMES = 20
FRAME_WIDTH = 1280
UNTRACKED_HEAD_SEC = 1.0  # shorter than this, holding the first known position is fine
TRACKED_WITHIN_SEC = 0.3  # a detection this close in time shows where the athlete is in a frame
MAX_POINT_ERROR = 0.1     # of the frame width: farther from the tracker's box, the model looked at someone else
STATES = {"action", "buildup", "waiting", "not_visible"}
RUNNING = {"action", "buildup"}
MODEL = "gemini-3.8-flash"
THINKING = "MEDIUM"


def _num(value: Any) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def sample_times(start: float, max_lead: float, known_from: float | None = None) -> list[float]:
    """From before the start (to the first recorded frame, at most max_lead) to the anchor or the first detection."""
    floor = max(0.0, start - max_lead)
    last = max(start + ANCHOR_SEC, known_from if known_from is not None else 0.0)
    step = max(STEP_SEC, (last - floor) / (MAX_FRAMES - 2))
    before = [round(start - i * step, 2) for i in range(1, int((start - floor) / step + 1e-6) + 1)]
    if floor == 0.0 and start > 0.1 and (not before or before[-1] > 0.1):
        before.append(0.0)
    after = [round(start + i * step, 2) for i in range(math.ceil((last - start) / step - 1e-6) + 1)]
    return sorted(before) + after


def tail_times(end: float, reported_end: float) -> list[float]:
    """From a second before the cut to the end the analyzer reported."""
    first = max(0.0, end - TAIL_ANCHOR_SEC)
    step = max(STEP_SEC, (reported_end - first) / (MAX_FRAMES - 1))
    return [round(first + i * step, 2) for i in range(int((reported_end - first) / step + 1e-6) + 1)]


def build_tail_prompt(event: dict[str, Any], sport: str, times: list[float],
                      tracked: list[tuple[float, float] | None]) -> str:
    person = str(event.get("athlete_description") or "the main athlete")[:200]
    what = str(event.get("description") or event.get("type") or "")[:200]
    where = "; ".join(f"[{y * 1000:.0f}, {x * 1000:.0f}] at {t:.1f}s"
                      for t, (x, y) in [(t, known) for t, known in zip(times, tracked) if known][-4:])
    return (
        f"Frames of one {sport} recording filmed by a drone, in time order, each labelled with its time in seconds. "
        f"One athlete: {person}. They perform this action: {what}\n"
        f"This is exactly who is meant, marked with yellow corners: {where}. Follow this one person FORWARD through the "
        "later frames. Other people do not count, even when they do the same or look alike.\n"
        "For EVERY frame give the point at the middle of that athlete as [y, x], 0-1000 of that frame (null when not "
        "visible), and exactly one state:\n"
        "  action: still performing the action, or falling, landing or stepping off right at its end\n"
        "  waiting: the action is over (swimming, lying, sitting, standing or walking afterwards)\n"
        "  not_visible: they cannot be recognised in this frame\n"
        'Answer with ONE JSON object and nothing else: {"frames": [{"t": <seconds>, "state": "<state>", '
        '"point": [y, x]}, ...]} '
        f"with exactly these times: {', '.join(f'{t:.1f}' for t in times)}"
    )


def build_prompt(event: dict[str, Any], sport: str, buildup: str, start: float, times: list[float],
                 tracked: list[tuple[float, float] | None]) -> str:
    person = str(event.get("athlete_description") or "the main athlete")[:200]
    what = str(event.get("description") or event.get("type") or "")[:200]
    where = "; ".join(f"[{y * 1000:.0f}, {x * 1000:.0f}] at {t:.1f}s"
                      for t, (x, y) in [(t, known) for t, known in zip(times, tracked) if known][:4])
    return (
        f"Frames of one {sport} recording filmed by a drone, in time order, each labelled with its time in seconds. "
        f"One athlete: {person}. From {start:.1f}s on they perform this action: {what}\n"
        f"This is exactly who is meant, marked with yellow corners: {where}. Follow this one person BACK through the "
        "earlier frames. Other people do not count, even when they do the same or look alike.\n"
        "For EVERY frame give the point at the middle of that athlete as [y, x], 0-1000 of that frame (null when not "
        "visible), and exactly one state:\n"
        "  action: performing the action\n"
        f"  buildup: moving directly into it without a pause ({buildup})\n"
        "  waiting: resting, sitting, lying still or drifting before it begins\n"
        "  not_visible: they cannot be recognised in this frame\n"
        'Answer with ONE JSON object and nothing else: {"frames": [{"t": <seconds>, "state": "<state>", '
        '"point": [y, x]}, ...]} '
        f"with exactly these times: {', '.join(f'{t:.1f}' for t in times)}"
    )


def parse(raw: str, times: list[float]) -> list[tuple[str, tuple[float, float] | None]] | None:
    """(state, (x, y) as frame fractions or None) per asked frame, or None: a skipped, invented or shifted frame makes
    the whole answer unusable."""
    try:
        rows = sorted(json.loads(raw[raw.index("{"):raw.rindex("}") + 1])["frames"], key=lambda row: float(row["t"]))
        out = []
        for row in rows:
            point = row.get("point")
            xy = (float(point[1]) / 1000, float(point[0]) / 1000) if point else None
            if xy is not None and not all(0.0 <= v <= 1.0 for v in xy):
                return None
            out.append((str(row["state"]).strip().lower(), xy))
        shifted = any(abs(float(row["t"]) - t) > 0.11 for row, t in zip(rows, times))
    except (ValueError, KeyError, TypeError, IndexError, AttributeError):
        return None
    if len(out) != len(times) or shifted or any(state not in STATES for state, _ in out):
        return None
    return out


def _tracked_center(detections: list[Any], track_id: Any, t: float) -> tuple[Any, float, float] | None:
    """(detection, x, y as frame fractions) of the athlete at t, following their earlier tracklets."""
    from pipeline.action_onset import _box, _f, stitched_actor_detections
    actor = stitched_actor_detections(detections, track_id)
    near = min(actor, key=lambda d: abs(float(_f(d, "time_sec")) - t), default=None)
    if near is None or abs(float(_f(near, "time_sec")) - t) > TRACKED_WITHIN_SEC:
        return None
    fw, fh = float(_f(near, "frame_width") or 0), float(_f(near, "frame_height") or 0)
    if fw <= 0 or fh <= 0:
        return None
    x1, y1, x2, y2 = _box(near)
    return near, (x1 + x2) / 2 / fw, (y1 + y2) / 2 / fh


def _same_person(answer: list[tuple[str, tuple[float, float] | None]],
                 tracked: list[tuple[float, float] | None]) -> bool:
    """The model's positions agree with the tracker's where both have one, and there is at least one such frame."""
    errors = sorted(max(abs(point[0] - known[0]), abs(point[1] - known[1]))
                    for (_, point), known in zip(answer, tracked) if point and known)
    return bool(errors) and errors[len(errors) // 2] <= MAX_POINT_ERROR


def conclude_tail(times: list[float], answer: list[tuple[str, tuple[float, float] | None]], end: float,
                  tracked: list[tuple[float, float] | None]) -> dict[str, Any] | None:
    """The last second of an unbroken run of action from the frames before the cut on, or None."""
    if not _same_person(answer, tracked):
        return None
    until, points = None, []
    for t, (state, point), known in zip(times, answer, tracked):
        if state not in RUNNING or not (point or known):
            break
        until = t
        if point and not known:
            points.append([t, round(point[0], 4), round(point[1], 4)])
    if until is None or until <= end:
        return None
    return {"observed_running_until_sec": until, "observed_tail_points": points}


def conclude(times: list[float], answer: list[tuple[str, tuple[float, float] | None]], start: float,
             tracked: list[tuple[float, float] | None]) -> dict[str, Any] | None:
    """The evidence for the cut and the crop, or None when the athlete was not recognised at the reported start, or the
    model put them somewhere else than the tracker did: then it looked at another person.

    `tracked` is the tracker's own position per frame, where it has one.
    """
    frames = [(t, state, point, known) for t, (state, point), known in zip(times, answer, tracked)]
    if any(state not in RUNNING for t, state, _, _ in frames if start <= t <= start + ANCHOR_SEC + 1e-6):
        return None
    if not _same_person(answer, tracked):
        return None
    placed = [(t, state, point if state in RUNNING else None, known) for t, state, point, known in frames]
    earliest, before = start, None
    for t, state, point, known in reversed([frame for frame in placed if frame[0] < start]):
        if state not in RUNNING or not (point or known):
            before = state
            break
        earliest = t
    if earliest <= 0.1:
        earliest = 0.0
    points = [[t, round(point[0], 4), round(point[1], 4)] for t, _, point, known in placed
              if point and not known and t >= earliest]
    return {"observed_running_from_sec": earliest, "observed_before": before, "observed_points": points}


def frame_jpegs(video_path: str, marks: list[Any | None], times: list[float]) -> list[bytes] | None:
    """The whole frame at each time, with corner marks around the tracker's box where it has one."""
    from PIL import Image, ImageDraw
    from pipeline.action_onset import _box, _f
    out = []
    with tempfile.TemporaryDirectory(prefix="onset-") as tmp:
        for i, (t, mark) in enumerate(zip(times, marks)):
            path = os.path.join(tmp, f"{i}.jpg")
            subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-ss", f"{t:.3f}", "-i", video_path, "-frames:v",
                            "1", "-vf", f"scale={FRAME_WIDTH}:-2", "-q:v", "4", path],
                           capture_output=True, timeout=60, check=True)
            if not os.path.exists(path):
                return None
            if mark is not None:
                with Image.open(path) as opened:
                    image = opened.convert("RGB")
                sx, sy = image.width / float(_f(mark, "frame_width")), image.height / float(_f(mark, "frame_height"))
                x1, y1, x2, y2 = _box(mark)
                x1, y1, x2, y2 = x1 * sx - 5, y1 * sy - 5, x2 * sx + 5, y2 * sy + 5
                draw = ImageDraw.Draw(image)
                for cx, cy, dx, dy in ((x1, y1, 8, 8), (x2, y1, -8, 8), (x1, y2, 8, -8), (x2, y2, -8, -8)):
                    draw.line([(cx + dx, cy), (cx, cy), (cx, cy + dy)], fill=(255, 255, 0), width=2)
                image.save(path, "JPEG", quality=88)
            with open(path, "rb") as handle:
                out.append(handle.read())
    return out


def default_ask(frames: list[tuple[float, bytes]], prompt: str) -> str:
    from google.genai import types
    from integrations.gemini import genai
    from pipeline.stages.analyzer import ask_for_json
    model = genai.GenerativeModel(model_name=MODEL, thinking_level=THINKING)
    parts: list[Any] = []
    for t, image in frames:
        parts += [f"Frame at {t:.1f}s:", types.Part.from_bytes(data=image, mime_type="image/jpeg")]
    return ask_for_json(lambda: (getattr(model.generate_content(
        [*parts, prompt], request_options={"timeout": 90}), "text", "") or "").strip())


def observe(event: dict[str, Any], video_path: str, detections: list[Any],
            ask: Callable[[list[tuple[float, bytes]], str], str] | None = None) -> dict[str, Any] | None:
    """What the frames before the start show, or None when there is nothing to ask or no usable answer."""
    from pipeline.sport_profiles import profile_for_event
    profile = profile_for_event(event)
    # Also asked when window refinement trimmed the reported start to where the tracker first detects the athlete (0229:
    # reported at 0.0 s and riding, first detected at 4.6 s).
    start, end = _num(event.get("start")), _num(event.get("end"))
    known_from = _num((event.get("window_refinement") or {}).get("first_track_sec"))
    track = event.get("target_track_id")
    if start is None or end is None or known_from is None or track in (None, "") or not os.path.exists(str(video_path)):
        return None
    if start < MIN_LEAD_SEC and known_from - start <= UNTRACKED_HEAD_SEC:
        return None
    times = [t for t in sample_times(start, profile.onset.max_lead_sec, known_from) if t < end]
    known = [_tracked_center(detections, track, t) for t in times]
    images = frame_jpegs(video_path, [k[0] if k else None for k in known], times)
    if images is None:
        return None
    tracked = [k[1:] if k else None for k in known]
    if not any(tracked):
        return None                       # nothing says which person is meant
    prompt = build_prompt(event, profile.profile_id, profile.onset.buildup_description, start, times, tracked)
    answer = parse((ask or default_ask)(list(zip(times, images)), prompt), times)
    return conclude(times, answer, start, tracked) if answer else None


def observe_tail(event: dict[str, Any], video_path: str, detections: list[Any],
                 ask: Callable[[list[tuple[float, bytes]], str], str] | None = None) -> dict[str, Any] | None:
    """Whether the action went on after the tracker lost the athlete, as the analyzer said."""
    from pipeline.sport_profiles import profile_for_event
    refinement = event.get("window_refinement") or {}
    end, reported = _num(event.get("end")), _num(event.get("llm_end"))
    if "track_lost_before_end" not in (refinement.get("reasons") or []) or end is None or reported is None:
        return None
    times = tail_times(end, reported)
    if reported - end < STEP_SEC or not os.path.exists(str(video_path)):
        return None
    known = [_tracked_center(detections, event.get("target_track_id"), t) for t in times]
    tracked = [k[1:] if k else None for k in known]
    images = frame_jpegs(video_path, [k[0] if k else None for k in known], times) if any(tracked) else None
    if images is None:
        return None
    prompt = build_tail_prompt(event, profile_for_event(event).profile_id, times, tracked)
    answer = parse((ask or default_ask)(list(zip(times, images)), prompt), times)
    seen = conclude_tail(times, answer, end, tracked) if answer else None
    if seen and seen["observed_running_until_sec"] == times[-1]:
        seen["observed_running_until_sec"] = reported     # running in every frame up to the reported end
    return seen


def enabled() -> bool:
    return os.getenv("SPORTREEL_OBSERVED_ONSET", "1").strip().lower() not in {"0", "false", "no", "off"}


def add_to_event(event: dict[str, Any], video_path: str, detections: list[Any]) -> dict[str, Any]:
    """The event with the observation in its `window_refinement`; unchanged when it could not be made."""
    refinement = event.get("window_refinement")
    if not enabled() or not isinstance(refinement, dict):
        return event
    name, found = os.path.basename(str(video_path)), {}
    for check, look in (("start", observe), ("end", observe_tail)):
        try:
            seen = look(event, video_path, detections)
        except Exception as exc:      # an unanswered question leaves the window as it is
            logger.warning("%s check skipped for %s at %s: %s", check, name, event.get(check), exc)
            continue
        if seen is None:
            continue
        found.update(seen)
        if check == "start":
            print(f"   👀 start check {name}: start {event.get('start')}s, running from "
                  f"{seen['observed_running_from_sec']}s, before that: {seen['observed_before']}, placed without the "
                  f"tracker: {len(seen['observed_points'])}")
        else:
            print(f"   👀 end check {name}: end {event.get('end')}s, still running at "
                  f"{seen['observed_running_until_sec']}s")
    if not found:
        return event
    points = found.get("observed_points", []) + found.pop("observed_tail_points", [])
    return {**event, "window_refinement": {**refinement, **found, "observed_points": points}}
