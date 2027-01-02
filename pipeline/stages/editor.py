"""
pipeline/stages/editor.py — FFmpeg reel compilation pipeline.
חותך קליפים ל-9:16, slow-mo אוטומטי ל-60fps, סדר נרטיבי, crossfade.
"""

import glob
import hashlib
import json
import logging
import os
import random
import re
import shutil
import subprocess
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

import config
from integrations import event_funnel as _funnel
from pipeline import render_failures
from pipeline.event_length import usable_window
from pipeline.window_policy import MAX_NORMAL_WINDOW
from integrations.ffmpeg import (
    get_duration as _get_duration,
    get_source_fps as _get_source_fps,
    get_source_info as _get_source_info,
)

logger = logging.getLogger(__name__)

# ── Quality issue accumulator (thread-safe — clips cut in parallel) ────────
_quality_issues: list[dict] = []
_quality_lock   = threading.Lock()


def _render_cache_params(output_fps: int | float) -> dict:
    """Hash all output-affecting quality settings, including logo bytes."""
    logo_path = Path(str(getattr(config, "LOGO_PATH", "") or ""))
    logo_digest = (
        hashlib.sha256(logo_path.read_bytes()).hexdigest()
        if logo_path.is_file() else "no_logo"
    )
    return {
        "codec": "libx264",
        "clip_crf": CLIP_CRF,
        "reel_crf": REEL_CRF,
        "preset": X264_PRESET,
        "fps": output_fps,
        "width": REEL_W,
        "height": REEL_H,
        "scale_flags": _SCALE_FLAGS,
        "logo_sha256": logo_digest,
        "slowmo_interpolate": bool(getattr(config, "SLOWMO_INTERPOLATE", False)),
        "athlete_text_overlay": bool(getattr(config, "ATHLETE_TEXT_OVERLAY", False)),
        "silent": True,
    }


def _valid_cached_reel(path: str, expected_fps: int | float) -> bool:
    """Fail closed on a cached non-MP4, wrong-size, wrong-FPS or audible artifact."""
    try:
        probe = subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries",
             "stream=codec_type,codec_name,width,height,avg_frame_rate",
             "-of", "json", path],
            capture_output=True, text=True, check=True, timeout=30,
        )
        streams = json.loads(probe.stdout).get("streams", [])
        video = next((x for x in streams if x.get("codec_type") == "video"), None)
        if video is None or any(x.get("codec_type") == "audio" for x in streams):
            return False
        if video.get("codec_name") != "h264":
            return False
        if int(video.get("width") or 0) != REEL_W or int(video.get("height") or 0) != REEL_H:
            return False
        num, den = str(video.get("avg_frame_rate", "0/1")).split("/", 1)
        actual_fps = float(num) / max(1.0, float(den))
        return abs(actual_fps - float(expected_fps)) <= 0.5
    except (OSError, ValueError, TypeError, subprocess.SubprocessError, KeyError):
        return False


def _log_quality_issue(video_path: str, event: dict, reason: str,
                        source_info: dict, mode: str) -> None:
    """Append a quality issue to the in-memory accumulator and quality_issues.jsonl."""
    entry = {
        "ts":            datetime.now().isoformat(timespec="seconds"),
        "video":         Path(video_path).name,
        "event_type":    event.get("type"),
        "reason":        reason,
        "mode":          mode,   # "targeted_fix" | "fixed" | "basic_mode"
        "resolution":    f"{source_info.get('width', 0)}x{source_info.get('height', 0)}",
        "fps":           source_info.get("fps"),
        "zoom_headroom": source_info.get("zoom_headroom"),
    }
    with _quality_lock:
        _quality_issues.append(entry)
    try:
        with open(config.QUALITY_LOG_FILE, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
    except OSError as e:
        logger.warning("Could not write quality log: %s", e)


def drain_quality_issues() -> list[dict]:
    """Return and clear accumulated quality issues since last call (called by run.py)."""
    with _quality_lock:
        issues = list(_quality_issues)
        _quality_issues.clear()
        return issues


def _safe_remove(path: str | None) -> None:
    if path:
        try:
            os.remove(path)
        except OSError:
            pass


def extract_frame(video_path: str, timestamp: float) -> str:
    """Extract a single JPEG frame at timestamp. Returns the frame path.

    Used by face matching (delivery / face_matcher) to grab a still for
    embedding computation. Raises on ffmpeg failure or missing output.
    """
    stem = Path(video_path).stem
    out_path = os.path.join(config.TMP_DIR, f"frame_{stem}_{timestamp:.3f}.jpg")
    subprocess.run([
        "ffmpeg", "-y",
        "-ss", str(max(0.0, timestamp)),
        "-i", video_path,
        "-frames:v", "1",
        "-q:v", "3",
        out_path,
    ], capture_output=True, timeout=30, check=True)
    if not os.path.exists(out_path):
        raise RuntimeError(f"Frame extraction failed for {video_path} @ {timestamp:.1f}s")
    return out_path


REEL_W, REEL_H  = 1080, 1920
XFADE_DUR       = 0.25   # average transition overlap — used for duration budgeting only
MAX_REEL_SEC    = 88     # מתחת ל-90s של Instagram Reels
SLOWMO_FPS_MIN  = 50     # fps מינימלי לslow-mo נייטיב; מתחת לזה → אינטרפולציה
SLOWMO_INTERP_FPS_MIN = 24  # מתחת לזה גם אינטרפולציה לא תציל
ZOOM_MIN_HEADROOM = 1.15  # min zoom_headroom before applying any zoom
TARGET_REEL_MIN = 12     # shorter reels → warn only
# One reel per athlete, up to the Instagram Reels 90s ceiling. Splitting at 30s
# scattered each athlete's session across 3-4 drafts; the product target is a
# single consolidated reel ≤90s.
TARGET_REEL_MAX = 85

# Encoding: intermediate clips get re-encoded again at compile, so they must be
# visually transparent (CRF 14) or the double generation visibly degrades the output.
CLIP_CRF  = os.getenv("CLIP_CRF", "12")
REEL_CRF  = os.getenv("REEL_CRF", "14")
X264_PRESET = os.getenv("X264_PRESET", "veryfast")
# Lanczos resampling for every scale step — portrait conversion upscales a
# 1080p landscape source ×1.78, where bicubic (default) visibly softens.
_SCALE_FLAGS = ":flags=lanczos"


def _clamp(start: float, end: float, video_path: str) -> tuple[float, float] | None:
    """Clamp event window to the source duration.

    Returns None when the event lies (almost) entirely beyond the source —
    those are hallucinated timestamps (Gemini sometimes reports times past the
    chunk length). Clamping them used to crush every such event into the same
    final 4 seconds of the video, producing several identical clips per reel.
    """
    total = _get_duration(video_path)
    if start >= total - 2.0:
        logger.warning("⚠️ Event [%.1f,%.1f] beyond source end (%.1fs) — dropped", start, end, total)
        return None
    start = max(0.0, min(start, total - 4))
    end   = min(end, total)
    if end - start < 4:
        end = min(start + 4, total)
    return round(start, 2), round(end, 2)


def _sanitize_events(events: list[dict], video_path: str) -> list[dict]:
    """Validate event windows against the real source duration and de-duplicate.

    - Drops events that start beyond the source end (hallucinated timestamps).
    - Trims ends that overrun the source.
    - Drops events whose window overlaps an already-kept higher-scored event by
      >40% — the same physical moment must never appear twice in one reel.
    """
    try:
        total = _get_duration(video_path)
    except Exception:
        return events
    valid: list[dict] = []
    for ev in events:
        s, e = float(ev["start"]), float(ev["end"])
        if s >= total - 2.0:
            logger.warning("⚠️ Dropping event '%s' [%.1f,%.1f] — beyond source end (%.1fs)",
                           ev.get("type", "?"), s, e, total)
            _funnel.record("sanitize_drop", source=Path(video_path).name, reason="beyond_source_end",
                           start=s, end=e, source_duration=round(total, 2))
            _funnel.record_left_out(video_path, ev, "timestamp_outside_chunk_bounds")
            continue
        window = usable_window(s, e, total, 4.0)
        e = min(e, total)
        if window is None:
            logger.info("Dropping event '%s' — only %.1fs remain inside source", ev.get("type", "?"), e - s)
            _funnel.record("sanitize_drop", source=Path(video_path).name, reason="shorter_than_4s_inside_source",
                           start=s, end=e, source_duration=round(total, 2))
            _funnel.record_left_out(video_path, ev, "insufficient_time_inside_chunk")
            continue
        if window[0] != s:
            ev = {**ev, "start": round(window[0], 2)}
        valid.append({**ev, "end": round(window[1], 2)})

    valid.sort(key=lambda ev: ev.get("score", 0), reverse=True)
    kept: list[dict] = []
    for ev in valid:
        s, e = ev["start"], ev["end"]
        dur  = e - s
        dup = False
        for k in kept:
            overlap = min(e, k["end"]) - max(s, k["start"])
            if overlap > 0.4 * min(dur, k["end"] - k["start"]):
                logger.info("Dropping duplicate event '%s' [%.1f,%.1f] — overlaps kept [%.1f,%.1f]",
                            ev.get("type", "?"), s, e, k["start"], k["end"])
                _funnel.record("sanitize_drop", source=Path(video_path).name, reason="duplicate_overlap",
                               start=s, end=e, kept_start=k["start"], kept_end=k["end"])
                _funnel.record_left_out(video_path, ev, "duplicate_source_window_before_render")
                dup = True
                break
        if not dup:
            kept.append(ev)
    return kept


# ── music picker ──────────────────────────────────────────────────────────

def _ensure_music_cache(music_dir: str) -> dict:
    """
    Load (or build) a BPM/energy metadata cache for all tracks in music_dir.
    Cache file: {music_dir}/.music_cache.json
    Entry invalidated when file mtime changes.
    Returns: {filename: {"bpm": float|None, "energy_score": float|None, "mtime": float}}
    """
    import json as _json

    cache_path = os.path.join(music_dir, ".music_cache.json")
    try:
        with open(cache_path) as f:
            cache = _json.load(f)
    except Exception:
        cache = {}

    files = (
        glob.glob(os.path.join(music_dir, "*.mp3")) +
        glob.glob(os.path.join(music_dir, "*.aac")) +
        glob.glob(os.path.join(music_dir, "*.m4a"))
    )

    changed = False
    for path in files:
        name  = Path(path).name
        mtime = os.path.getmtime(path)
        if name in cache and abs(cache[name].get("mtime", 0) - mtime) < 1:
            continue
        info = _analyze_music(path, 30.0)
        cache[name] = {
            "bpm":          info["bpm"],
            "energy_score": info["energy_score"],
            "mtime":        mtime,
        }
        changed = True

    if changed:
        try:
            tmp = cache_path + ".tmp"
            with open(tmp, "w") as f:
                _json.dump(cache, f)
            os.replace(tmp, cache_path)
        except Exception as e:
            logger.debug("Music cache save failed: %s", e)

    return cache


def _pick_music(sport: str = "") -> str | None:
    """Pick the best-matching music track for the given sport.
    Selection is BPM-weighted (70%) + energy-weighted (30%).
    Falls back to random.choice() if cache is empty or librosa unavailable.
    """
    music_dir = getattr(config, "MUSIC_DIR", "music")
    files = (
        glob.glob(os.path.join(music_dir, "*.mp3")) +
        glob.glob(os.path.join(music_dir, "*.aac")) +
        glob.glob(os.path.join(music_dir, "*.m4a"))
    )
    if not files:
        return None

    cache = _ensure_music_cache(music_dir)

    lo, hi  = _SPORT_BPM.get(sport.lower(), _SPORT_BPM["_default"])
    mid     = (lo + hi) / 2.0
    bpm_rng = (hi - lo) / 2.0 or 1.0

    scored: list[tuple[float, str]] = []
    for path in files:
        name  = Path(path).name
        entry = cache.get(name, {})
        bpm   = entry.get("bpm")
        eng   = entry.get("energy_score") or 0.5

        if bpm and bpm > 0:
            bpm_score = max(0.0, 1.0 - abs(bpm - mid) / (bpm_rng * 2))
        else:
            bpm_score = 0.5

        scored.append((bpm_score * 0.7 + eng * 0.3, path))

    if not scored:
        chosen = random.choice(files)
    else:
        scored.sort(reverse=True)
        top3   = [p for _, p in scored[:3]]
        chosen = random.choice(top3)

    print(f"🎵 Music: {Path(chosen).name}")
    return chosen


def _compute_cut_times(durations: list[float],
                       transitions: list[str] | None = None) -> list[float]:
    """מחשב את זמני החיתוך (xfade offsets) בריל המורכב — קלט ליישור beats."""
    n = len(durations)
    if n <= 1:
        return []
    pairs = _pair_transitions(n, transitions)
    cuts = [round(durations[0] - pairs[0][1], 3)]
    cumulative = durations[0] + durations[1] - pairs[0][1]
    for i in range(2, n):
        dur_i = pairs[i - 1][1]
        cuts.append(round(cumulative - dur_i, 3))
        cumulative += durations[i] - dur_i
    return cuts


def _analyze_music(mp3_path: str, video_duration: float,
                   cut_times: list[float] | None = None) -> dict:
    """
    Analyzes a music file and returns optimal overlay parameters for a given video duration.

    Algorithm without cut_times:
      1. Detect BPM and beat grid via librosa.
      2. Find the highest-energy window of video_duration length (the "drop").
      3. Snap start to the nearest beat on-grid.

    Algorithm with cut_times (beat-cut alignment):
      1-2 as above, then:
      3. For every beat in the top-30%-energy windows, score how well
         the beat grid aligns to the video cut timestamps.
         score = average distance from each cut to its nearest beat.
      4. Pick the start beat with the lowest score.

    Returns dict with keys:
      bpm             — detected BPM (float) or None if librosa unavailable
      start_sec       — where to start playing the track (beat-snapped)
      atempo          — FFmpeg atempo factor (0.90–1.10, or 1.0 if no stretch)
      trim_dur        — seconds to read from source (None if needs_loop)
      needs_loop      — True when track is too short even after max stretch
      energy_score    — normalized energy of the selected window [0–1]
      alignment_error — average beat-cut distance in seconds (None if no cuts given)
    """
    _default = {
        "bpm": None, "start_sec": 0.0, "atempo": 1.0,
        "trim_dur": video_duration, "needs_loop": False,
        "energy_score": None, "alignment_error": None,
    }
    try:
        import librosa
        import numpy as np
        from numpy.lib.stride_tricks import sliding_window_view
    except ImportError:
        print("  ⚠️  librosa not installed — naive music start (pip install librosa soundfile)")
        return _default

    try:
        y, sr = librosa.load(mp3_path, sr=None)
        hop_length = 512
        total_dur  = float(len(y) / sr)

        # ── BPM + beat grid ───────────────────────────────────────────────
        tempo, beat_times = librosa.beat.beat_track(
            y=y, sr=sr, units="time", hop_length=hop_length,
        )
        bpm = float(np.squeeze(tempo))

        # ── energy envelope + sliding-window means ────────────────────────
        onset_env     = librosa.onset.onset_strength(y=y, sr=sr, hop_length=hop_length)
        window_frames = int(video_duration * sr / hop_length)

        if len(onset_env) > window_frames:
            windows      = sliding_window_view(onset_env, window_frames)
            window_means = windows.mean(axis=1)
        else:
            window_means = np.array([onset_env.mean()])

        max_energy = float(np.max(window_means)) + 1e-9

        # ── choose start_sec ──────────────────────────────────────────────
        alignment_error: float | None = None

        if cut_times and len(beat_times) > 0:
            # Beat-cut alignment: find beat start where beats ≈ cut timestamps
            energy_threshold = float(np.percentile(window_means, 70))
            best_score       = float("inf")
            best_start: float | None = None
            best_energy      = 0.0

            for beat_t in beat_times:
                available = total_dur - beat_t
                if available < video_duration * 0.9:
                    continue
                beat_frame = min(int(beat_t * sr / hop_length), len(window_means) - 1)
                if window_means[beat_frame] < energy_threshold:
                    continue

                atempo_cand = 1.0 if available >= video_duration else available / video_duration

                # average distance from each cut to its nearest beat
                score = sum(
                    float(np.min(np.abs(beat_times - (beat_t + ct * atempo_cand))))
                    for ct in cut_times
                ) / len(cut_times)

                if score < best_score:
                    best_score  = score
                    best_start  = beat_t
                    best_energy = float(window_means[beat_frame] / max_energy)

            if best_start is not None:
                start_sec       = float(best_start)
                alignment_error = round(best_score, 3)
            else:
                # No valid beat in high-energy window — fall back to drop
                best_frame = int(np.argmax(window_means))
                start_sec  = float(librosa.frames_to_time(best_frame, sr=sr, hop_length=hop_length))
                beats_after = beat_times[beat_times >= start_sec]
                if len(beats_after):
                    start_sec = float(beats_after[0])
                f = min(int(start_sec * sr / hop_length), len(window_means) - 1)
                best_energy = float(window_means[f] / max_energy)
        else:
            # Pure energy-based drop + beat snap
            best_frame  = int(np.argmax(window_means))
            start_sec   = float(librosa.frames_to_time(best_frame, sr=sr, hop_length=hop_length))
            beats_after = beat_times[beat_times >= start_sec]
            if len(beats_after):
                start_sec = float(beats_after[0])
            f = min(int(start_sec * sr / hop_length), len(window_means) - 1)
            best_energy = float(window_means[f] / max_energy)

        # ── compute atempo / loop flags ───────────────────────────────────
        available = total_dur - start_sec
        if available >= video_duration:
            atempo, trim_dur, needs_loop = 1.0, video_duration, False
        elif available >= video_duration * 0.9:
            atempo    = round(available / video_duration, 4)
            trim_dur  = round(available, 3)
            needs_loop = False
        else:
            atempo, trim_dur, needs_loop = 1.0, None, True

        return {
            "bpm":             round(bpm, 1),
            "start_sec":       round(start_sec, 3),
            "atempo":          atempo,
            "trim_dur":        trim_dur,
            "needs_loop":      needs_loop,
            "energy_score":    round(best_energy, 3),
            "alignment_error": alignment_error,
        }

    except Exception as e:
        logger.warning("Music analysis failed for %s: %s", Path(mp3_path).name, e)
        return _default


def analyze_music_library(video_duration: float) -> list[dict]:
    """
    סורק את MUSIC_DIR, מנתח כל שיר ומחזיר דוח כושר-הלבשה לריל באורך video_duration.
    מועיל כדי להחליט איזה שיר להכניס לספרייה ואיך הוא יתנהג.
    """
    music_dir = getattr(config, "MUSIC_DIR", "music")
    files = (
        glob.glob(os.path.join(music_dir, "*.mp3")) +
        glob.glob(os.path.join(music_dir, "*.aac")) +
        glob.glob(os.path.join(music_dir, "*.m4a"))
    )
    if not files:
        print(f"⚠️  No music files found in '{music_dir}'")
        return []

    print(f"\n🎵 Music Library Analysis — target reel: {video_duration:.0f}s")
    print(f"   Found {len(files)} track(s) in '{music_dir}'\n")

    results = []
    for path in sorted(files):
        name = Path(path).name
        info = _analyze_music(path, video_duration)

        bpm_str   = f"{info['bpm']:.0f} BPM" if info["bpm"] else "? BPM"
        start_str = f"start @ {info['start_sec']:.1f}s"
        if info["needs_loop"]:
            fit_str = "🔁 loop needed (track too short)"
        elif abs(info["atempo"] - 1.0) < 0.005:
            fit_str = "✅ perfect fit"
        elif info["atempo"] < 1.0:
            pct = round((1 - info["atempo"]) * 100, 1)
            fit_str = f"🐌 slow down {pct}% to fill reel"
        else:
            pct = round((info["atempo"] - 1) * 100, 1)
            fit_str = f"⚡ speed up {pct}% to trim to reel"

        energy_str = f"energy={info['energy_score']:.2f}" if info["energy_score"] is not None else ""
        align_str  = (f"cuts±{info['alignment_error']:.2f}s" if info.get("alignment_error") is not None
                      else "[energy-based, no cut data]")
        print(f"  🎵 {name}")
        print(f"     {bpm_str} · {start_str} · {fit_str} · {energy_str} · {align_str}")
        results.append({"file": name, **info})

    return results

# ── Sport-specific color grade base values (contrast, saturation, brightness) ─
_COLOR_PROFILES: dict[str, tuple[float, float, float]] = {
    "surfing":       (1.18, 1.40, 0.03),
    "swimming":      (1.15, 1.30, 0.04),
    "football":      (1.12, 1.18, 0.01),
    "soccer":        (1.12, 1.18, 0.01),
    "basketball":    (1.08, 1.12, 0.03),
    "skateboarding": (1.22, 1.20, -0.02),
    "skiing":        (1.20, 1.15, 0.05),
    "snowboarding":  (1.20, 1.18, 0.05),
    "parkour":       (1.15, 1.20, -0.01),
    "cycling":       (1.10, 1.22, 0.02),
    "motocross":     (1.18, 1.25, -0.01),
    "_default":      (1.12, 1.22, 0.02),
}

# ── Per-event-type color grade deltas (contrast, saturation, brightness) ──────
_TYPE_GRADE_DELTA: dict[str, tuple[float, float, float]] = {
    "aerial":     (+0.03, +0.08, +0.04),  # sky/sun: brighter, more vivid
    "gap_jump":   (+0.02, +0.06, +0.03),
    "jump":       (+0.02, +0.05, +0.03),
    "flip":       (+0.02, +0.06, +0.03),
    "kicker":     (+0.02, +0.05, +0.02),
    "goal":       (+0.02, +0.07, +0.02),  # high-emotion moment: boost saturation
    "save":       (+0.02, +0.05, +0.01),
    "tackle":     (+0.01, +0.04, +0.00),
    "tube_ride":  (+0.05, -0.10,  0.00),  # underwater: contrasty, desaturated
    "barrel":     (+0.05, -0.10,  0.00),
    "underwater": (+0.04, -0.12, +0.03),
    "night":      (+0.08, +0.05, +0.06),  # low light: lift + sharpen
    "wipeout":    ( 0.00, -0.05,  0.00),  # slightly desaturate wipeouts
    "crash":      ( 0.00, -0.05,  0.00),
}

# ── Per-event-type zoom and slowmo constraints ─────────────────────────────────
_TYPE_HINTS: dict[str, dict] = {
    # Aerial/trick — enforce zoom-in and slowmo for all apex moments
    "aerial":       {"zoom_floor": 1.3, "slowmo_min": True},
    "gap_jump":     {"zoom_floor": 1.3, "slowmo_min": True},
    "trick":        {"zoom_floor": 1.2, "slowmo_min": True},
    "flip":         {"zoom_floor": 1.3, "slowmo_min": True},
    "kicker":       {"zoom_floor": 1.2, "slowmo_min": True},
    "jump":         {"zoom_floor": 1.2, "slowmo_min": True},
    "landing":      {"zoom_floor": 1.2, "slowmo_min": True},
    "grind":        {"zoom_floor": 1.2, "slowmo_min": True},
    "manual":       {"zoom_floor": 1.2, "slowmo_min": True},
    # Ball-sport contact moments — zoom + slowmo
    "goal":         {"zoom_floor": 1.2, "slowmo_min": True},
    "save":         {"zoom_floor": 1.2, "slowmo_min": True},
    "tackle":       {"zoom_floor": 1.1, "slowmo_min": True},
    "shot":         {"zoom_floor": 1.1, "slowmo_min": True},
    "header":       {"zoom_floor": 1.1, "slowmo_min": True},
    # Tense moments: zoom but no forced slowmo
    "near_miss":    {"zoom_floor": 1.2},
    # Enclosed action: tighter crop on athlete
    "tube_ride":    {"zoom_floor": 1.2},
    "barrel":       {"zoom_floor": 1.2},
    # Wipeouts/crashes: keep wide, no slowmo
    "wipeout":      {"zoom_ceil": 1.05, "slowmo_max": False},
    "crash":        {"zoom_ceil": 1.05, "slowmo_max": False},
    # Setup/approach moments: keep wide
    "paddle":       {"zoom_ceil": 1.1},
    "approach":     {"zoom_ceil": 1.1},
    "walk":         {"zoom_ceil": 1.05},
}


def _build_grade(sport: str, score: int, event_type: str) -> str:
    """Build dynamic FFmpeg eq filter string from sport base + score boost + type delta."""
    base_c, base_s, base_b = _COLOR_PROFILES.get(sport.lower(), _COLOR_PROFILES["_default"])
    score_s = (score - 7) * 0.02   # score 10 → +0.06 sat; score 5 → -0.04 sat
    dc, ds, db = _TYPE_GRADE_DELTA.get(event_type.lower(), (0.0, 0.0, 0.0))
    contrast   = round(base_c + dc, 3)
    saturation = round(max(0.5, base_s + score_s + ds), 3)
    brightness = round(base_b + db, 3)
    return f"eq=contrast={contrast}:saturation={saturation}:brightness={brightness}"


_SPORT_BPM: dict[str, tuple[int, int]] = {
    "surfing":       (85,  120),
    "swimming":      (80,  115),
    "skateboarding": (120, 160),
    "skiing":        (100, 130),
    "snowboarding":  (100, 130),
    "football":      (120, 145),
    "soccer":        (120, 145),
    "basketball":    (115, 140),
    "cycling":       (110, 135),
    "motocross":     (130, 165),
    "parkour":       (120, 150),
    "_default":      (100, 140),
}


def _find_font() -> str | None:
    """Find a bold system font for drawtext overlays. Returns None if unavailable."""
    candidates = [
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/ubuntu/Ubuntu-Bold.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
        "/System/Library/Fonts/Helvetica.ttc",
        "/System/Library/Fonts/Arial Bold.ttf",
    ]
    return next((p for p in candidates if os.path.exists(p)), None)


def _est_clip_dur(ev: dict, slowmo_capable: bool) -> float:  # noqa: ARG001
    """Estimate cut_clip() output duration for partition budgeting.
    Returns raw duration — _enforce_single_slowmo will reduce slowmo to one clip per
    reel (the climax), so using per-event slowmo hints here over-counts and causes
    unnecessary partition splits. _group_dur adds the climax slowmo expansion once.
    """
    return ev["end"] - ev["start"]


def one_reel_per_athlete() -> bool:
    """Operator rule (2026-11-07): exactly one reel per athlete from all of that athlete's moments in the run,
    whatever its length (no ≤85 s parts, no identity-split rows). SPORTREEL_ONE_REEL_PER_ATHLETE=0 restores
    the length-capped parts and the split-to-single identity gate."""
    return os.getenv("SPORTREEL_ONE_REEL_PER_ATHLETE", "1").strip().lower() not in {"0", "false", "no", "off"}


def _partition_events(
    events: list[dict],
    slowmo_capable: bool,
    target_max: float = TARGET_REEL_MAX,
) -> list[list[dict]]:
    """
    Split events into reel-sized partitions (each ≤ target_max seconds).
    Events are sorted by score descending so each reel gets the best remaining events.
    Returns a list of event groups; each group is then narrative-ordered independently.

    Duration estimate uses _est_clip_dur() which accounts for score/focus/slowmo depth.
    Xfade subtracts XFADE_DUR per transition.
    """
    if not events:
        return []
    if one_reel_per_athlete():
        # Operator rule (2026-11-07): one reel per athlete with every kept moment, whatever its length.
        return [list(sorted(events, key=lambda e: e["score"], reverse=True))]

    def _group_dur(grp: list[dict]) -> float:
        if not grp:
            return 0.0
        base = sum(e["end"] - e["start"] for e in grp) - XFADE_DUR * (len(grp) - 1)
        if slowmo_capable:
            # Only the highest-scored clip (climax) will get slowmo after _enforce_single_slowmo
            climax = max(grp, key=lambda e: e["score"])
            raw_c  = climax["end"] - climax["start"]
            sc     = int(climax.get("score", 7))
            if sc >= 9:    sm_frac, slow_factor = 0.50, 2.5
            elif sc >= 7:  sm_frac, slow_factor = 0.40, 2.0
            else:          sm_frac, slow_factor = 0.30, 1.5
            base += raw_c * (sm_frac * slow_factor - sm_frac)
        return base

    # Best events first → each reel gets the highest-quality moments available
    remaining = sorted(events, key=lambda e: e["score"], reverse=True)

    partitions: list[list[dict]] = []
    current: list[dict] = []

    for ev in remaining:
        test = current + [ev]
        if current and _group_dur(test) > target_max:
            partitions.append(current)
            current = [ev]
        else:
            current = test

    if current:
        partitions.append(current)

    if len(partitions) > 1:
        logger.info(
            "Events split into %d reels (total %d events, est. %.0fs total)",
            len(partitions), len(events),
            sum(_group_dur(p) for p in partitions),
        )
    return partitions


def _ev_slowmo(ev: dict) -> bool:
    return bool(ev.get("edit", {}).get("slowmo", False))


def _break_slowmo_runs(events: list[dict]) -> list[dict]:
    """Reorder events to avoid consecutive slowmo=true clips (sluggish pacing).

    Positions 0 (opener) and n-1 (climax) are fixed — only inner positions are
    swapped. Swaps the second clip in each slowmo pair with the nearest inner
    non-slowmo clip. Preserves rough score order, only breaks adjacency.
    """
    if len(events) <= 2:
        return events
    result = list(events)
    n = len(result)
    for _ in range(n):
        changed = False
        for i in range(n - 1):
            if _ev_slowmo(result[i]) and _ev_slowmo(result[i + 1]):
                # Swap result[i+1] with nearest non-slowmo in inner range
                # Inner range: positions 1..n-2 (never touch pos 0 or n-1)
                j = next((k for k in range(i + 2, n - 1)
                          if not _ev_slowmo(result[k])), None)
                if j is not None:
                    result[i + 1], result[j] = result[j], result[i + 1]
                    changed = True
        if not changed:
            break
    return result


def _enforce_single_slowmo(events: list[dict]) -> list[dict]:
    """Enforce editorial rule: at most ONE slowmo per reel — the climax (last event),
    and only when it earned it.

    Slow-motion is an emphasis tool, not a default: it applies only when Gemini
    flagged the moment as slowmo-worthy AND the score is >= 8 (a genuinely
    impressive move). All non-climax events get slowmo stripped. The climax is
    marked with _is_climax so cut_clip() knows which clip may run long.
    Shallow-copies event + edit dicts — does not mutate input.
    """
    if not events:
        return events
    last = len(events) - 1
    result = []
    for i, ev in enumerate(events):
        edit = dict(ev.get("edit") or {})
        edit["slowmo"] = (
            i == last
            and bool(edit.get("slowmo", False))
            and int(ev.get("score", 0)) >= 8
        )
        result.append({**ev, "edit": edit, "_is_climax": i == last})
    return result


def _narrative_order(events: list[dict]) -> list[dict]:
    """
    מסדר קליפים לפי עקרון narrative arc:
      פתיחה חזקה (2nd best) → בנייה עולה → שיא (best) בסוף.
    מחיל _break_slowmo_runs ואז _enforce_single_slowmo:
    רק הקליפ האחרון (climax) יקבל slowmo.

    מחקרים על רשתות חברתיות: הצופה זוכר את הקליפ הראשון והאחרון.
    לכן: opener חזק ← build ← CLIMAX.
    """
    if len(events) <= 2:
        return _enforce_single_slowmo(sorted(events, key=lambda e: e["score"]))

    by_score = sorted(events, key=lambda e: e["score"], reverse=True)
    opener   = by_score[1]                                      # 2nd best → hook
    climax   = by_score[0]                                      # best → climax
    middle   = sorted(by_score[2:], key=lambda e: e["score"])  # rest ascending

    # Break consecutive slowmo pairs, then strip slowmo from all except climax.
    return _enforce_single_slowmo(_break_slowmo_runs([opener] + middle + [climax]))


# ── שלב 1: חיתוך קליפ בודד ────────────────────────────────────────────────

def _cut_clip_with_qa(
    video_path: str,
    event: dict,
    index: int,
    slowmo: bool = False,
    sport: str = "",
    source_info: dict | None = None,
    session_peak: int = 10,
    target_fps: int | None = None,
) -> str | None:
    """cut_clip() wrapper: QA → reason-specific fix → basic mode fallback."""
    clip = cut_clip(video_path, event, index, slowmo, sport, source_info, session_peak, target_fps)
    if not clip or not config.QA_CROP_CHECK:
        return clip

    from pipeline.stages.analyzer import _qa_check_clip
    reason = _qa_check_clip(clip, event)
    if reason == "PASS":
        return clip

    # Stage 1 failed — log and apply targeted fix
    si = source_info or {}
    logger.warning("QA %s clip %d (%s)", reason, index, Path(clip).name)
    print(f"  ⚠️ QA {reason} — retrying with targeted fix...")
    _log_quality_issue(video_path, event, reason, si, "targeted_fix")
    _safe_remove(clip)

    if reason == "FRAMING":
        cx = event.get("crop_x", 0.5)
        corrected = {**event, "crop_x": round(0.5 + (0.5 - cx) * 0.5, 4)}
        retry = cut_clip(video_path, corrected, index + 500, slowmo, sport, source_info, session_peak, target_fps)
    elif reason == "POOR_CLOSEUP":
        corrected = {**event, "edit": {**event.get("edit", {}), "zoom": 1.0, "focus": "full"}}
        retry = cut_clip(video_path, corrected, index + 500, slowmo, sport, source_info, session_peak, target_fps)
    elif reason == "MOTION_BLUR":
        retry = cut_clip(video_path, event, index + 500, False, sport, source_info, session_peak, target_fps)
    else:
        # LIGHTING or unrecognised — targeted fix won't help; go straight to basic
        retry = None

    # Stage 2: check if targeted fix resolved it
    if retry and _qa_check_clip(retry, event) == "PASS":
        _log_quality_issue(video_path, event, reason, si, "fixed")
        return retry

    # Stage 3 final — basic mode: full width, no zoom, no slow-mo. No further QA.
    _safe_remove(retry)
    _log_quality_issue(video_path, event, reason, si, "basic_mode")
    print(f"  📽️  Basic mode — full width, no zoom, no slow-mo")
    basic = {**event, "edit": {**event.get("edit", {}), "zoom": 1.0,
                               "slowmo": False, "focus": "full"}}
    return cut_clip(video_path, basic, index + 1000, False, sport, source_info, session_peak, target_fps)


def cut_clip(
    video_path: str,
    event: dict,
    index: int,
    slowmo: bool = False,
    sport: str = "",
    source_info: dict | None = None,
    session_peak: int = 10,
    target_fps: int | None = None,
) -> str | None:
    """
    חותך רגע שיא:
    - 9:16 zoom-crop ממורכז על האתלט לפי crop_x
    - zoom adapts to source resolution (4K→up to 1.8×, 1080p→1.0×)
    - Gemini edit_hints (event["edit"]) set artistic intent; source_info caps technically
    - slow-mo speed-ramp if source fps >= SLOWMO_FPS_MIN
    - sport-specific color grade + fade
    - ללא אודיו
    """
    _clamped = _clamp(event["start"], event["end"], video_path)
    if _clamped is None:
        return None
    start, end = _clamped
    input_dur  = end - start
    event_type = event.get("type", "highlight")
    # Pacing: cap non-climax clips so the reel stays tight — but trim from the
    # FRONT (excess buildup), never the back: cutting the tail ends waves/rides
    # before their outcome, which reads as "the software cut my wave short".
    # This is a fallback safety net for callers that reach cut_clip without going
    # through pipeline.window_policy's phase-aware cap (which already applies the
    # same MAX_NORMAL_WINDOW before this function runs in the normal install path).
    # Shares the constant with window_policy so the two caps cannot drift apart.
    _NONCLIMAX_CAP = MAX_NORMAL_WINDOW
    _is_climax = bool(event.get("_is_climax", False))
    if not _is_climax and input_dur > _NONCLIMAX_CAP:
        start     = round(end - _NONCLIMAX_CAP, 2)
        input_dur = _NONCLIMAX_CAP
    if _is_climax:
        # Single-clip-reel climax cap (marked by create_reel for 1-event partitions)
        _event_cap = float(event.get("_cap_dur", 0))
        if _event_cap:
            end       = min(end, start + _event_cap)
            input_dur = min(input_dur, _event_cap)

    if (event["start"], event["end"]) != (start, end):
        logger.warning("⚠️ Timestamps clamped [%.1f,%.1f]→[%.1f,%.1f]",
                       event["start"], event["end"], start, end)

    # ── Three-layer edit decisions: zoom + focus + slowmo ────────────────────
    # Layer 1: Gemini's artistic direction
    edit_hints     = event.get("edit") or {}
    requested_zoom = float(edit_hints.get("zoom", 1.0))
    requested_sm   = bool(edit_hints.get("slowmo", slowmo))
    focus          = str(edit_hints.get("focus", "full")).lower()
    score          = int(event.get("score", 7))
    # Normalize score relative to the session's actual peak so a score-8 in a
    # peak-8 session gets the same treatment as a score-10 in a peak-10 session.
    if session_peak and 0 < session_peak < 10:
        score = round(min(10, score * 10 / session_peak))

    # Layer 2: source quality constraints (technical ceiling)
    if source_info is None:
        source_info = _get_source_info(video_path)
    zoom_headroom = source_info.get("zoom_headroom", 1.0)
    can_slowmo    = source_info.get("can_slowmo", True)
    source_fps    = float(source_info.get("fps", 30.0))
    source_height = int(source_info.get("height", 1080))

    # Quality floor: low-res sources can't survive zoom/upscale — force basic framing
    low_res_source = source_height < config.MIN_SOURCE_HEIGHT
    if low_res_source:
        logger.warning("Source %dp < %dp quality floor — forcing wide framing, no zoom",
                       source_height, config.MIN_SOURCE_HEIGHT)
        _log_quality_issue(video_path, event, "LOW_RES_SOURCE", source_info, "basic_mode")

    # Merge zoom: artistic intent capped by technical ceiling
    if zoom_headroom >= ZOOM_MIN_HEADROOM and not low_res_source:
        applied_zoom = min(requested_zoom, zoom_headroom * 0.9)
        applied_zoom = max(1.0, applied_zoom)
    else:
        applied_zoom = 1.0
        if requested_zoom > 1.1:
            logger.debug("Zoom ×%.1f requested but headroom only ×%.2f — no zoom applied",
                         requested_zoom, zoom_headroom)

    # Slow-mo: native when source fps supplies the extra frames (≥50fps);
    # otherwise motion-interpolated (optical flow) so 30fps drone footage still
    # gets dramatic slow-mo instead of silently dropping the effect.
    _interp_capable = (
        config.SLOWMO_INTERPOLATE
        and not can_slowmo
        and source_fps >= SLOWMO_INTERP_FPS_MIN
        and not low_res_source
    )
    _sm_capable = can_slowmo or _interp_capable
    use_slowmo  = requested_sm and _sm_capable
    if requested_sm and not _sm_capable:
        logger.warning("slowmo requested but source %.0ffps too low even for interpolation",
                       source_fps)

    # Layer 3: event-type constraints — floor/ceiling on zoom, force/block slowmo
    type_hint = _TYPE_HINTS.get(event_type.lower(), {})
    if "zoom_floor" in type_hint and zoom_headroom >= ZOOM_MIN_HEADROOM and not low_res_source:
        applied_zoom = max(applied_zoom, min(type_hint["zoom_floor"], zoom_headroom * 0.9))
    if "zoom_ceil" in type_hint:
        applied_zoom = min(applied_zoom, type_hint["zoom_ceil"])
    # Note: type hints may BLOCK slowmo (wipeout/crash) but never force it —
    # slow-motion is reserved for moments Gemini explicitly flagged as worthy.
    if not type_hint.get("slowmo_max", True):
        use_slowmo = False  # type forbids slowmo (wipeout, crash)

    slowmo_interp = use_slowmo and not can_slowmo  # interpolated (optical flow) path

    # Slow-mo as brief emphasis: slow only ~2.5s of source around the action
    # peak. Spreading slow-mo across 40-50% of the clip (the old behaviour) made
    # reels feel stretched and unnatural — emphasis only works when it is short.
    # Interpolated slow-mo is gentler (1.5×): at 2× a 24fps source drops to an
    # effective 12fps and optical flow turns the athlete to mush.
    if use_slowmo:
        slow_factor = 1.5 if slowmo_interp else 2.0
        sm_frac     = round(min(0.30, 2.5 / max(input_dur, 0.1)), 3)
        sm_pts_expr = f"{slow_factor}*(PTS-STARTPTS)"
    else:
        sm_frac, sm_pts_expr, slow_factor = 0.40, "PTS-STARTPTS", 1.0

    # Optical-flow frame synthesis appended to the slowed segment only (it's
    # far too expensive to run on the whole clip).
    _interp_filter = (
        f",minterpolate=fps=30:mi_mode=mci:mc_mode=aobmc:me_mode=bidir:vsbmc=1"
        if slowmo_interp else ""
    )

    # Log non-trivial edit decisions
    if applied_zoom > 1.05 or use_slowmo != slowmo:
        zoom_str = f"zoom×{applied_zoom:.1f}[{focus}]" if applied_zoom > 1.05 else "zoom×1.0"
        sm_str   = f"slowmo[score={score}]" if use_slowmo else "no-slowmo"
        print(f"  📐 {zoom_str} (headroom×{zoom_headroom:.1f}) | {sm_str}")

    # ── Crop filter strings ────────────────────────────────────────────────
    crop_x = max(0.0, min(1.0, float(event.get("crop_x", 0.5))))
    crop_y = max(0.0, min(1.0, float(event.get("crop_y", 0.65))))

    # Wide (1.0×): scale to REEL_H height, crop REEL_W wide centred on crop_x
    half_w  = REEL_W // 2
    fg_wide = (
        f"scale=iw*{REEL_H}/ih:{REEL_H}{_SCALE_FLAGS},"
        f"crop={REEL_W}:{REEL_H}:"
        f"'max(0,min(iw-{REEL_W},trunc(iw*{crop_x:.4f}-{half_w})))':0"
    )

    # Zoomed: crop smaller region then scale up; crop_y positions athlete vertically
    if applied_zoom > 1.05:
        crop_w      = int(REEL_W / applied_zoom)
        crop_h      = int(REEL_H / applied_zoom)
        half_crop_w = crop_w // 2
        y_center    = int(crop_y * REEL_H)
        y_offset    = max(0, min(REEL_H - crop_h, y_center - crop_h // 2))
        fg_zoom = (
            f"scale=iw*{REEL_H}/ih:{REEL_H}{_SCALE_FLAGS},"
            f"crop={crop_w}:{crop_h}:"
            f"'max(0,min(iw-{crop_w},trunc(iw*{crop_x:.4f}-{half_crop_w})))':{y_offset},"
            f"scale={REEL_W}:{REEL_H}{_SCALE_FLAGS}"
        )
    else:
        fg_zoom = fg_wide  # no zoom headroom — fall back to wide

    # ── Foreground pipeline + speed ramp ──────────────────────────────────
    # Dynamic grade: sport base + score saturation boost + event-type micro-adjust
    grade = _build_grade(sport, score, event_type)
    # Sharpening scales with score
    unsharp_str = "unsharp=5:5:0.80" if score >= 9 else ("unsharp=5:5:0.65" if score >= 7 else "unsharp=5:5:0.50")

    use_peak_focus  = focus == "peak"  and applied_zoom > 1.05
    use_entry_focus = focus == "entry" and applied_zoom > 1.05

    if use_peak_focus:
        # 3-section: wide | zoomed+slowmo | wide  (30/40/30 split)
        pk_t1 = round(input_dur * 0.30, 3)
        pk_t2 = round(input_dur * 0.70, 3)
        mid_pts = sm_pts_expr if use_slowmo else "PTS-STARTPTS"
        fg_section = (
            f"[fg_in]split=3[f1][f2][f3];"
            f"[f1]trim=0:{pk_t1},setpts=PTS-STARTPTS,{fg_wide}[fs1];"
            f"[f2]trim={pk_t1}:{pk_t2},setpts={mid_pts}{_interp_filter},{fg_zoom}[fs2];"
            f"[f3]trim={pk_t2}:{input_dur:.3f},setpts=PTS-STARTPTS,{fg_wide}[fs3];"
            f"[fs1][fs2][fs3]concat=n=3:v=1:a=0[fg]"
        )
        output_dur = round(pk_t1 + (pk_t2 - pk_t1) * slow_factor + (input_dur - pk_t2), 3)
        overlay_sink = ","
        ramp         = ""

    elif use_entry_focus:
        # 2-section: zoomed+slowmo | wide  (first sm_frac, then rest)
        en_t1   = round(input_dur * sm_frac, 3)
        en_pts  = sm_pts_expr if use_slowmo else "PTS-STARTPTS"
        fg_section = (
            f"[fg_in]split=2[f1][f2];"
            f"[f1]trim=0:{en_t1},setpts={en_pts}{_interp_filter},{fg_zoom}[fs1];"
            f"[f2]trim={en_t1}:{input_dur:.3f},setpts=PTS-STARTPTS,{fg_wide}[fs2];"
            f"[fs1][fs2]concat=n=2:v=1:a=0[fg]"
        )
        output_dur = round(en_t1 * slow_factor + (input_dur - en_t1), 3)
        overlay_sink = ","
        ramp         = ""

    else:
        fg_section   = None
        fg_crop      = fg_zoom if applied_zoom > 1.05 else fg_wide
        if use_slowmo:
            _peak_center = 0.65   # peak near end of clip → better payoff score
            t1 = round(max(0.0,              input_dur * (_peak_center - sm_frac / 2)), 3)
            t2 = round(min(input_dur * 0.95, input_dur * (_peak_center + sm_frac / 2)), 3)
            overlay_sink = "[merged];"
            ramp = (
                f"[merged]split=3[s1_in][s2_in][s3_in];"
                f"[s1_in]trim=0:{t1},setpts=PTS-STARTPTS[s1];"
                f"[s2_in]trim={t1}:{t2},setpts={sm_pts_expr}{_interp_filter}[s2];"
                f"[s3_in]trim={t2}:{input_dur:.3f},setpts=PTS-STARTPTS[s3];"
                f"[s1][s2][s3]concat=n=3:v=1:a=0[ramped];"
                f"[ramped]"
            )
        else:
            overlay_sink = ","
            ramp         = ""
        output_dur = round(input_dur * ((1 - sm_frac) + sm_frac * slow_factor), 3)

    os.makedirs(config.TMP_DIR, exist_ok=True)
    out = os.path.join(config.TMP_DIR, f"{Path(video_path).stem}_clip{index:02d}.mp4")

    # ── Assemble full FFmpeg filter_complex ───────────────────────────────
    bg_filter = (
        f"[bg_in]scale={REEL_W}:{REEL_H}:force_original_aspect_ratio=increase,"
        f"crop={REEL_W}:{REEL_H},gblur=sigma=25:steps=2[bg]"
    )
    # No per-clip fade in/out: combined with the reel's crossfades it created a
    # double-dip to black at every join ("fade soup"). The reel-level fade in/out
    # is applied once in compile_reel; joins are handled purely by xfade.
    post_grade = (
        f"{grade},"
        f"{unsharp_str}"
        f"[out]"
    )

    if use_peak_focus or use_entry_focus:
        vf = (
            f"[0:v]split[bg_in][fg_in];"
            f"{bg_filter};"
            f"{fg_section};"
            f"[bg][fg]overlay=(W-w)/2:(H-h)/2,"
            f"{post_grade}"
        )
    else:
        vf = (
            f"[0:v]split[bg_in][fg_in];"
            f"{bg_filter};"
            f"[fg_in]{fg_crop}[fg];"
            f"[bg][fg]overlay=(W-w)/2:(H-h)/2{overlay_sink}"
            f"{ramp}"
            f"{post_grade}"
        )

    slowmo_tag = (" [🐢 speed-ramp+interp]" if (use_slowmo and slowmo_interp)
                  else " [🐢 speed-ramp]" if use_slowmo else "")
    print(f"🎬 Clip {index}: {start:.1f}s→{end:.1f}s [{event_type}] "
          f"({input_dur:.1f}s in / {output_dur:.1f}s out){slowmo_tag}")

    # Preserve source frame rate up to 60fps — forcing 60fps sources down to 30
    # visibly degrades motion smoothness for no benefit (Reels support 60fps).
    # target_fps overrides (set per-reel so all clips in one reel match for xfade).
    out_fps = target_fps or (60 if source_fps >= 50 else 30)

    cmd = [
        "ffmpeg", "-y",
        "-ss", str(start),
        "-t", str(input_dur),       # input option: read exactly input_dur from source
        "-i", video_path,
        "-filter_complex", vf,
        "-map", "[out]",
        "-t", str(output_dur),      # output option: cap at output_dur (2× for slow-mo)
        "-an",
        "-c:v", "libx264",
        "-profile:v", "high",       # H.264 High Profile — תקן ל-1080p
        "-crf", CLIP_CRF,           # near-transparent: clip gets re-encoded at compile
        "-preset", X264_PRESET,
        "-r", str(out_fps),
        "-g", str(out_fps * 2),     # GOP = 2s — תקן Azure/Teams (default של FFmpeg 250f ≈ 8s)
        "-pix_fmt", "yuv420p",      # 4:2:0 chroma subsampling — חובה לאינסטגרם
        "-colorspace", "bt709",     # BT.709 — תקן Microsoft ל-HD מעל 720p
        "-color_primaries", "bt709",
        "-color_trc", "bt709",
        "-x264-params", "colorprim=bt709:transfer=bt709:colormatrix=bt709",
        "-movflags", "+faststart",
        out,
    ]

    def _remove_partial() -> None:
        try: os.remove(out)
        except OSError: pass

    # Optical-flow interpolation is CPU-heavy — allow extra time for those clips
    _clip_timeout = 900 if slowmo_interp else 300
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=_clip_timeout)
        if r.returncode != 0:
            logger.error("FFmpeg clip %d: %s", index, r.stderr[-1500:])
            print(f"❌ Clip {index} failed: {r.stderr[-300:]}")
            render_failures.note(r.returncode, r.stderr)
            _remove_partial()
            return None
        return out
    except subprocess.TimeoutExpired:
        print(f"❌ Clip {index} timed out")
        render_failures.note(None, "timed out")
        _remove_partial()
        return None
    except FileNotFoundError:
        print("❌ FFmpeg not found — install: sudo apt install ffmpeg")
        return None
    except Exception as e:
        logger.error("Clip %d unexpected: %s", index, e)
        _remove_partial()
        return None


# ── שלב 2: compilation לריל אחד ──────────────────────────────────────────

# Natural transitions: sports reels live on fast cuts. "cut" is a 0.12s micro-fade
# (visually a hard cut, but masks any frame mismatch), "fade"/"slide" are quick
# dissolves, "zoom" is reserved for the build-up into the climax.
_TRANSITION_MAP: dict[str, tuple[str, float]] = {
    "cut":   ("fade",   0.12),   # reads as a hard cut — high-impact moments
    "slide": ("fade",   0.22),   # quick dissolve — general purpose default
    "fade":  ("fade",   0.40),   # soft cross-fade — calm/flowing moments
    "zoom":  ("zoomin", 0.45),   # zoom-in — building intensity before climax
}
_DEFAULT_TRANSITION: tuple[str, float] = ("fade", 0.22)


def _pair_transitions(n: int, transitions: list[str] | None) -> list[tuple[str, float]]:
    """Resolve the (xfade_name, duration) for each of the n-1 clip joins.
    Join i sits between clip i and clip i+1 and uses clip i's transition_out."""
    pairs = []
    for i in range(n - 1):
        key = transitions[i] if transitions and i < len(transitions) else None
        pairs.append(_TRANSITION_MAP.get(key, _DEFAULT_TRANSITION))
    return pairs


def _events_with_rendered_timeline(
    events: list[dict],
    clip_paths: list[str],
    transitions: list[str] | None = None,
) -> list[dict]:
    """Attach immutable event IDs and actual clip offsets used by final QA repair."""
    if len(events) != len(clip_paths):
        raise ValueError("rendered timeline events and clips must have equal length")
    durations = [_get_duration(path) for path in clip_paths]
    pairs = _pair_transitions(len(events), transitions)
    cursor = 0.0
    out: list[dict] = []
    for index, (event, duration) in enumerate(zip(events, durations)):
        start = round(cursor, 3)
        end = round(start + max(0.0, float(duration)), 3)
        event_id = str(event.get("event_id") or event.get("id") or f"event_{index:03d}")
        out.append({
            **event,
            "event_id": event_id,
            "rendered_timeline_start": start,
            "rendered_timeline_end": end,
            "rendered_clip_duration": round(max(0.0, float(duration)), 3),
            "rendered_occurrence": "teaser" if event.get("_teaser") else "primary",
        })
        overlap = pairs[index][1] if index < len(pairs) else 0.0
        cursor = max(start, end - overlap)
    return out


def _xfade_filter(
    n: int,
    durations: list[float],
    transitions: list[str] | None = None,
) -> str:
    """Build xfade filter_complex between n clips.
    transitions: optional list[str] of Gemini transition_out values per clip.
    """
    if n == 1:
        return "[0:v]null[xfout]"

    pairs = _pair_transitions(n, transitions)

    parts      = []
    name0, dur0 = pairs[0]
    offset     = round(durations[0] - dur0, 3)
    out_lbl    = "[xfout]" if n == 2 else "[xf1]"
    parts.append(
        f"[0:v][1:v]xfade=transition={name0}:duration={dur0}:offset={offset}{out_lbl}"
    )

    cumulative = durations[0] + durations[1] - dur0
    for i in range(2, n):
        name_i, dur_i = pairs[i - 1]
        offset  = round(cumulative - dur_i, 3)
        prev    = "[xf1]" if i == 2 else f"[xf{i-1}]"
        out_lbl = "[xfout]" if i == n - 1 else f"[xf{i}]"
        parts.append(
            f"{prev}[{i}:v]xfade=transition={name_i}:duration={dur_i}:offset={offset}{out_lbl}"
        )
        cumulative += durations[i] - dur_i

    return ";".join(parts)


def _add_loop_bookend(reel_path: str, total_dur: float, has_audio: bool = False) -> None:
    """Append 0.6s reprise of the reel's opening to create a visual loop point.

    Takes 0.6s of content starting at 0.35s (after opener fade-in), crossfades it
    as a dissolve at the reel's end. Replaces file in-place; silently preserves
    original if ffmpeg fails.
    """
    if total_dur < 8.0:
        return
    ECHO_START = 0.35
    ECHO_DUR   = 0.60
    XFADE_ECH  = 0.35
    offset     = round(total_dur - XFADE_ECH, 3)
    tmp        = reel_path + ".bookend.mp4"
    cmd = [
        "ffmpeg", "-y",
        "-i", reel_path, "-i", reel_path,
        "-filter_complex", (
            f"[1:v]trim={ECHO_START:.2f}:{ECHO_START + ECHO_DUR:.2f},"
            f"setpts=PTS-STARTPTS,"
            f"fade=t=out:st={ECHO_DUR - XFADE_ECH:.2f}:d={XFADE_ECH:.2f}[echo];"
            f"[0:v][echo]xfade=transition=dissolve:"
            f"duration={XFADE_ECH:.2f}:offset={offset:.3f}[out]"
        ),
        "-map", "[out]",
        *(["-map", "0:a", "-c:a", "copy"] if has_audio else ["-an"]),
        # This re-encodes the ENTIRE reel (3rd H.264 generation after clip CRF14
        # and compile CRF16) — must be near-transparent or the whole reel softens.
        "-c:v", "libx264", "-preset", X264_PRESET, "-crf", REEL_CRF,
        "-pix_fmt", "yuv420p", "-movflags", "+faststart",
        tmp,
    ]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
        if r.returncode == 0:
            os.replace(tmp, reel_path)
        else:
            logger.debug("Loop bookend failed: %s", r.stderr[-200:])
    except Exception as exc:
        logger.debug("Loop bookend error (keeping original): %s", exc)
    finally:
        try:
            os.remove(tmp)
        except OSError:
            pass


def _finalize_compile_command(cmd: list[str]) -> list[str]:
    """Seam for pipeline.quality_preserving_framing: expands deferred (single-pass) clip inputs.

    Identity by default. With single-pass rendering the clip "files" are render specs, and this turns
    the compile into ONE ffmpeg pass that reads the sources directly (one lossy encode per reel).
    """
    return cmd


# Seconds of render wall time allowed per second of reel. Run 42814819534 (4 vCPU, QA running alongside)
# needed up to 8.8 s per reel second (a 53 s reel took 469 s, a 69 s reel 448 s); a fixed 600 s limit would have
# killed a reel near the 90 s maximum and dropped it to the much slower per-clip fallback.
_COMPILE_TIMEOUT_PER_REEL_SEC = 15.0
_COMPILE_TIMEOUT_MIN_SEC = 600


def _compile_timeout(total_dur: float) -> int:
    """Hang guard for the reel encode, scaled to the reel length (never below the old 600 s)."""
    try:
        return int(max(_COMPILE_TIMEOUT_MIN_SEC, 120 + _COMPILE_TIMEOUT_PER_REEL_SEC * max(0.0, float(total_dur))))
    except (TypeError, ValueError):
        return _COMPILE_TIMEOUT_MIN_SEC


def compile_reel(
    clip_paths: list[str],
    logo_path: str,
    output_path: str,
    sport: str = "",
    athlete_label: str = "",
    music_path: str | None = None,
    transitions: list[str] | None = None,
    style: dict | None = None,
    fps: int = 30,
) -> str | None:
    """מחבר קליפים לריל אחד עם xfade + לוגו watermark."""
    n = len(clip_paths)
    if n == 0:
        return None

    with ThreadPoolExecutor(max_workers=min(n, config.MAX_CUT_WORKERS)) as _pool:
        durations = list(_pool.map(_get_duration, clip_paths))

    # Infer pace from style (if provided) or from clip durations as fallback.
    # Fast pace → prefer "cut" transitions when Gemini didn't specify per-clip.
    # Must run BEFORE duration math — transition choice affects join overlap.
    if style:
        pace = style.get("pace", "moderate")
    else:
        avg_dur = sum(durations) / n if n else 10.0
        pace = "fast" if avg_dur < 8 else ("slow" if avg_dur > 15 else "moderate")

    if pace == "fast" and not transitions:
        transitions = ["cut"] * n
    elif pace == "slow" and not transitions:
        transitions = ["fade"] * n

    _pair_durs = [d for _, d in _pair_transitions(n, transitions)]
    total_dur  = sum(durations) - sum(_pair_durs)

    if total_dur > MAX_REEL_SEC:
        logger.warning("⚠️ Reel %.0fs > 90s Instagram limit", total_dur)
        print(f"⚠️ Reel {total_dur:.0f}s — exceeds Instagram 90s limit")

    inputs   = []
    for p in clip_paths:
        inputs += ["-i", p]

    has_logo = logo_path and Path(logo_path).exists()
    logo_idx = n
    if has_logo:
        inputs += ["-i", logo_path]

    xfade_f = _xfade_filter(n, durations, transitions=transitions)

    # Reel-level fade in/out — applied ONCE here instead of per-clip, so joins
    # stay clean (no double dip-to-black at every transition).
    # 0.25 s unless a controlled A/B sets SPORTREEL_REEL_FADE_IN_SEC (retention audit 2026-11-15).
    from pipeline.retention_metrics import reel_fade_in_sec
    _reel_fade_in  = reel_fade_in_sec(0.25)
    _reel_fade_out = 0.40
    xfade_f += (
        (f";[xfout]fade=t=in:st=0:d={_reel_fade_in}," if _reel_fade_in > 0 else ";[xfout]")
        + f"fade=t=out:st={max(0.0, total_dur - _reel_fade_out):.3f}:d={_reel_fade_out}[faded]"
    )

    if has_logo:
        logo_w = REEL_W // 13
        logo_f = (
            f"[{logo_idx}:v]scale={logo_w}:-1,format=rgba,"
            f"colorchannelmixer=aa=0.85[logo];"
            f"[faded][logo]overlay=W-w-20:H-h-20[final]"
        )
        filter_complex = xfade_f + ";" + logo_f
        map_out = "[final]"
    else:
        filter_complex = xfade_f
        map_out = "[faded]"

    # Athlete lower-third text overlay — disabled by default: the identity label
    # ("red shirt #7") is an internal matching string, not viewer-facing content.
    display_text = athlete_label[:25].strip() if config.ATHLETE_TEXT_OVERLAY else ""
    font_path    = _find_font()
    if display_text and font_path:
        safe_text  = display_text.replace("'", "\\'").replace(":", "\\:")
        prev_label = map_out.strip("[]")
        _TEASER_END = 2.5 + XFADE_DUR          # teaser clip + xfade into main content
        _text_dur   = 3.0
        _text_st    = round(max(_TEASER_END + 0.5, total_dur * 0.4), 3)
        _text_en    = round(min(total_dur - 1.5, _text_st + _text_dur), 3)
        drawtext_f = (
            f"[{prev_label}]drawtext="
            f"fontfile={font_path}:"
            f"text='{safe_text}':"
            f"fontsize=52:fontcolor=white:"
            f"box=1:boxcolor=black@0.55:boxborderw=10:"
            f"x=(w-text_w)/2:y=h-260:"
            f"enable='between(t,{_text_st},{_text_en})':"
            f"alpha='if(lt(t,{_text_st + 0.3:.3f}),(t-{_text_st:.3f})/0.3,"
            f"if(gt(t,{_text_en - 0.3:.3f}),({_text_en:.3f}-t)/0.3,1))'[captioned]"
        )
        filter_complex += ";" + drawtext_f
        map_out = "[captioned]"

    cut_times = _compute_cut_times(durations, transitions)
    has_music = bool(music_path)
    music_idx  = n + (1 if has_logo else 0)
    if has_music:
        mx        = _analyze_music(music_path, total_dur, cut_times=cut_times)
        fade_st   = max(0.0, total_dur - 2.0)
        audio_pre = "dynaudnorm=p=0.95:m=30,afade=t=in:st=0:d=1.5,"

        if mx["needs_loop"]:
            audio_f = (
                f"atrim=start={mx['start_sec']:.3f},"
                f"aloop=loop=-1:size=2000000000,"
                f"atrim=duration={total_dur:.3f},"
                f"{audio_pre}"
                f"afade=t=out:st={fade_st:.3f}:d=2"
            )
        elif abs(mx["atempo"] - 1.0) > 0.005:
            audio_f = (
                f"atrim=start={mx['start_sec']:.3f}:duration={mx['trim_dur']:.3f},"
                f"atempo={mx['atempo']:.4f},"
                f"{audio_pre}"
                f"afade=t=out:st={fade_st:.3f}:d=2"
            )
        else:
            audio_f = (
                f"atrim=start={mx['start_sec']:.3f}:duration={total_dur:.3f},"
                f"{audio_pre}"
                f"afade=t=out:st={fade_st:.3f}:d=2"
            )

        inputs += ["-i", music_path]
        filter_complex += f";[{music_idx}:a]{audio_f}[aout]"

        bpm_str   = f"{mx['bpm']:.0f}bpm" if mx["bpm"] else "?"
        fit_label = ("loop" if mx["needs_loop"]
                     else f"×{mx['atempo']:.3f}" if abs(mx["atempo"] - 1.0) > 0.005
                     else "exact")
        align_str = (f", cuts±{mx['alignment_error']:.2f}s"
                     if mx["alignment_error"] is not None else "")
        print(f"🎵 {Path(music_path).name} — {bpm_str}, sync@{mx['start_sec']:.1f}s{align_str}, {fit_label}")

    music_tag = f" + 🎵 {Path(music_path).name}" if has_music else ""
    cmd = [
        "ffmpeg", "-y",
        *inputs,
        "-filter_complex", filter_complex,
        "-map", map_out,
        *(["-map", "[aout]"] if has_music else ["-an"]),
        "-c:v", "libx264",
        "-profile:v", "high",       # H.264 High Profile — תקן ל-1080p
        "-crf", REEL_CRF,
        "-preset", X264_PRESET,
        "-r", str(fps),
        "-g", str(fps * 2),         # GOP = 2s — תקן Azure/Teams
        "-pix_fmt", "yuv420p",      # 4:2:0 chroma subsampling — חובה לאינסטגרם
        "-colorspace", "bt709",     # BT.709 — תקן Microsoft ל-HD מעל 720p
        "-color_primaries", "bt709",
        "-color_trc", "bt709",
        "-x264-params", "colorprim=bt709:transfer=bt709:colormatrix=bt709",
        *(["-c:a", "aac", "-b:a", "192k", "-ar", "44100"] if has_music else []),
        "-movflags", "+faststart",
        output_path,
    ]

    print(f"🎬 Compiling: {n} clip(s), {total_dur:.0f}s → {Path(output_path).name}{music_tag}")
    try:
        r = subprocess.run(_finalize_compile_command(cmd), capture_output=True, text=True,
                           timeout=_compile_timeout(total_dur))
        if r.returncode != 0:
            logger.error("Reel compile: %s", r.stderr[-2000:])
            print(f"❌ Compile failed: {r.stderr[-400:]}")
            render_failures.note(r.returncode, r.stderr)
            return None

        size_mb = os.path.getsize(output_path) / 1_000_000
        print(f"✅ Reel ready: {output_path} ({size_mb:.1f} MB, {total_dur:.0f}s)")
        return output_path

    except subprocess.TimeoutExpired:
        print("❌ Compilation timed out")
        render_failures.note(None, "timed out")
        return None
    except Exception as e:
        logger.error("Reel compile unexpected: %s", e)
        return None


def _multi_reel_stem(first_stem: str, athlete_label: str, part_index: int, part_count: int) -> str:
    """Return a deterministic collision-resistant reel stem per athlete/part."""
    identity = str(athlete_label or "unknown athlete").strip().lower()
    digest = hashlib.sha256(identity.encode("utf-8")).hexdigest()[:10]
    suffix = f"_p{part_index + 1}" if part_count > 1 else ""
    return f"MULTI_{first_stem}_a{digest}{suffix}"


def compile_multi_source_reel(appearances: list[dict], sport: str = "",
                               athlete_label: str = "",
                               _events_out: list | None = None) -> list[str]:
    """
    Creates reels for one athlete using clips that may come from different source videos.

    Args:
        appearances:    list of {"path": source_video_path, "events": [...]}
        sport:          activity label for color grading (e.g. "surfing", "football")
        athlete_label:  short athlete description for lower-third text overlay
        _events_out:    optional list; if provided, (reel_path, ordered_events) tuples
                        are appended for each produced reel (enables per-partition metadata)

    Returns list of compiled reel paths (one per partition; may be multiple if athlete
    has many high-scoring events that would exceed TARGET_REEL_MAX in a single reel).
    """
    if not appearances:
        _funnel.record("compile_no_reel", athlete=athlete_label, reason="no_appearances")
        print(f"  ⚠️  No reel for '{athlete_label[:60]}': the cluster has no source appearances")
        return []

    # Attach source path to each event so we can look it up after narrative ordering.
    # Sanitize per-source first: drops hallucinated timestamps and deduplicates moments
    # within each clip so a bad source doesn't corrupt the cross-source reel.
    all_events: list[dict] = []
    events_in = 0
    for app in appearances:
        events_in += len(app["events"])
        sanitized = _sanitize_events(app["events"], app["path"])
        for ev in sanitized:
            all_events.append({**ev, "_src": app["path"]})

    if not all_events:
        reason = "cluster_has_no_events" if not events_in else "all_events_dropped_by_sanitize"
        _funnel.record("compile_no_reel", athlete=athlete_label, reason=reason, events_in=events_in,
                       appearances=len(appearances))
        print(f"  ⚠️  No reel for '{athlete_label[:60]}': {reason} (events_in={events_in}, "
              f"appearances={len(appearances)})")
        return []

    session_peak   = max((ev.get("score", 7) for ev in all_events), default=7)
    _src_fpses     = [_get_source_fps(app["path"]) for app in appearances]
    slowmo_capable = (any(f >= SLOWMO_FPS_MIN for f in _src_fpses)
                      or (config.SLOWMO_INTERPOLATE
                          and any(f >= SLOWMO_INTERP_FPS_MIN for f in _src_fpses)))
    # Uniform fps across the whole reel — xfade needs matching frame rates
    reel_fps       = 60 if all(f >= 50 for f in _src_fpses) else 30
    partitions     = _partition_events(all_events, slowmo_capable)
    first_stem     = Path(appearances[0]["path"]).stem
    reels: list[str] = []
    if not partitions:
        _funnel.record("compile_no_reel", athlete=athlete_label, reason="partition_empty",
                       events_in=events_in, events_after_sanitize=len(all_events))
        print(f"  ⚠️  No reel for '{athlete_label[:60]}': partition_empty "
              f"(events_after_sanitize={len(all_events)})")

    for part_idx, part_events in enumerate(partitions):
        ordered = _narrative_order(part_events)

        # Teaser loop: prepend a 2.5s preview of the climax as the very first clip.
        # Structure: [flash of climax PEAK] → [opener] → [build] → [full climax]
        # The flash samples around the 65% mark of the climax — not its start,
        # which is buildup and would open the reel with 2.5s of nothing.
        _climax_ev  = ordered[-1]
        _preview_dur = 2.5
        _climax_src_dur = _climax_ev["end"] - _climax_ev["start"]
        from pipeline.performance_reel_policy import should_prepend_teaser
        if should_prepend_teaser(ordered) and len(ordered) >= 2 and _climax_src_dur > _preview_dur + 2.0:
            _peak_t        = _climax_ev["start"] + _climax_src_dur * 0.65
            _preview_start = min(_peak_t - _preview_dur / 2,
                                 _climax_ev["end"] - _preview_dur)
            _preview_start = max(_preview_start, _climax_ev["start"])
            _preview_ev = {
                **_climax_ev,
                "start":   _preview_start,
                "end":     _preview_start + _preview_dur,
                "_teaser": True,  # intentional cold-open duplicate — QA loop must not treat as defect
                "edit": {
                    **(_climax_ev.get("edit") or {}),
                    "slowmo":         False,
                    "focus":          "full",
                    "zoom":           1.0,
                    "transition_out": "cut",
                },
            }
            ordered = [_preview_ev] + ordered

        event_transitions = [ev.get("edit", {}).get("transition_out", "slide") for ev in ordered]
        reel_stem = _multi_reel_stem(first_stem, athlete_label, part_idx, len(partitions))
        reel_path = os.path.join(config.TMP_DIR, f"{reel_stem}.mp4")

        # OPT-07: Real render cache pre-check before cutting clips or calling FFmpeg
        from pipeline.render_qa_cache import compute_render_signature, get_cached_render, put_cached_render
        _part_app_map: dict[str, list[dict]] = {}
        for _ev in ordered:
            _s_path = _ev.get("_src") or appearances[0]["path"]
            _clean_ev = {k: v for k, v in _ev.items() if k != "_src"}
            _part_app_map.setdefault(_s_path, []).append(_clean_ev)
        _part_apps = [{"path": p, "events": evs} for p, evs in _part_app_map.items()]
        _render_sig = compute_render_signature(
            _part_apps,
            sport=sport,
            athlete_label=athlete_label,
            ffmpeg_params=_render_cache_params(reel_fps),
        )
        _hit, _cached_events = get_cached_render(_render_sig, reel_path)
        if _hit and _cached_events is not None and _valid_cached_reel(reel_path, reel_fps):
            print(f"♻️  Render cache hit for '{reel_stem}.mp4' (sig={_render_sig[:12]}) — skipping FFmpeg render")
            reels.append(reel_path)
            if _events_out is not None:
                _events_out.append((reel_path, _cached_events))
            continue
        # "zoom" transition only makes sense on the penultimate clip (builds to climax)
        _n = len(ordered)
        _has_zoom = "zoom" in event_transitions
        event_transitions = [
            t if (t != "zoom" or i == _n - 2) else "slide"
            for i, t in enumerate(event_transitions)
        ]
        if _has_zoom and _n >= 3:
            event_transitions[_n - 2] = "zoom"
        idx_base          = 91 + part_idx * 50

        # Keep _src on the ordered events (the QA re-edit loop needs the source
        # mapping); pass a cleaned copy to the cutting tasks.
        tasks = []
        src_info_cache: dict[str, dict] = {}
        for i, event in enumerate(ordered):
            src    = event["_src"]
            if src not in src_info_cache:
                src_info_cache[src] = _get_source_info(src)
            si     = src_info_cache[src]
            slowmo = si["can_slowmo"]
            clean  = {k: v for k, v in event.items() if k != "_src"}
            tasks.append((i, src, clean, slowmo, si))

        clip_paths = []
        with ThreadPoolExecutor(max_workers=config.MAX_CUT_WORKERS) as pool:
            future_map = {
                pool.submit(_cut_clip_with_qa, src, ev, idx_base + i, sw, sport, si,
                            session_peak, reel_fps): i
                for i, src, ev, sw, si in tasks
            }
            results: dict[int, str] = {}
            for fut, i in future_map.items():
                clip = fut.result()
                if clip:
                    results[i] = clip
        successful_indices = sorted(results)
        clip_paths = [results[i] for i in successful_indices]
        rendered_transitions = [event_transitions[i] for i in successful_indices]
        rendered_events = _events_with_rendered_timeline(
            [ordered[i] for i in successful_indices],
            clip_paths,
            rendered_transitions,
        )

        if not clip_paths:
            label = athlete_label or "unknown athlete"
            logger.warning("⚠️ '%s': all clips failed to cut — no reel produced", label)
            print(f"❌ No clips produced for '{label}' — reel skipped (check event timestamps)")
            continue

        reel_stem = _multi_reel_stem(first_stem, athlete_label, part_idx, len(partitions))
        reel_path = os.path.join(config.TMP_DIR, f"{reel_stem}.mp4")

        # Silent-only output: do not duplicate cut clips for legacy beat-sync music.
        try:
            reel_clean = compile_reel(clip_paths, config.LOGO_PATH, reel_path,
                                      sport=sport, athlete_label=athlete_label,
                                      transitions=rendered_transitions, fps=reel_fps)
            if reel_clean:
                reels.append(reel_clean)
                if _events_out is not None:
                    _events_out.append((reel_clean, rendered_events))
                put_cached_render(_render_sig, reel_clean, rendered_events)

        finally:
            for p in clip_paths:
                try: os.remove(p)
                except OSError: pass

    return reels


# Discover preview: a short, small, watermarked excerpt. The customer must not be able to keep the reel
# without buying it, so the preview is never the whole clip, never full resolution, and carries a watermark
# across the whole frame for its whole length. The clean full-length file is stored separately and is
# handed out only after a verified payment.
PREVIEW_FRACTION = float(os.getenv("PREVIEW_FRACTION", "0.4"))
PREVIEW_MAX_SEC = float(os.getenv("PREVIEW_MAX_SEC", "12"))
PREVIEW_MIN_SEC = float(os.getenv("PREVIEW_MIN_SEC", "3"))
PREVIEW_MAX_FRACTION = 0.6  # a very short reel still keeps part of itself back
PREVIEW_WIDTH = int(os.getenv("PREVIEW_WIDTH", "720"))


def probe_duration(path: str) -> float:
    out = subprocess.check_output(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", path],
        text=True, timeout=30)
    return float(out.strip())


def preview_seconds(full_duration: float) -> float:
    """Length of the Discover preview for a reel of `full_duration` seconds: PREVIEW_FRACTION of it, at most
    PREVIEW_MAX_SEC, at least PREVIEW_MIN_SEC, and never more than PREVIEW_MAX_FRACTION of the reel."""
    if not full_duration or full_duration <= 0:
        raise ValueError("preview needs a positive reel duration")
    wanted = min(max(full_duration * PREVIEW_FRACTION, PREVIEW_MIN_SEC), PREVIEW_MAX_SEC)
    return round(min(wanted, full_duration * PREVIEW_MAX_FRACTION), 2)


def _preview_watermark_filter(athlete_label: str) -> str:
    """Tiled diagonal-looking PREVIEW marks over the whole frame plus a centre banner."""
    safe = re.sub(r"[^A-Za-z0-9 #.,_-]", "", athlete_label)[:40].strip()
    tiles = []
    for row, y in enumerate(("0.10", "0.28", "0.46", "0.64", "0.82")):
        for x in (("0.04", "0.54") if row % 2 == 0 else ("0.28", "0.76")):
            tiles.append(
                "drawtext=text='PREVIEW':fontsize=h/26:fontcolor=white@0.42:"
                f"x=w*{x}:y=h*{y}:shadowcolor=black@0.45:shadowx=2:shadowy=2")
    banner = (
        "drawtext=text='PREVIEW - BUY FOR THE FULL CLIP':fontsize=h/36:fontcolor=white@0.9:"
        "x=(w-text_w)/2:y=h*0.93:box=1:boxcolor=black@0.55:boxborderw=10")
    parts = tiles + [banner]
    if safe:
        parts.append(
            f"drawtext=text='{safe}':fontsize=h/44:fontcolor=white@0.75:"
            "x=(w-text_w)/2:y=h*0.045:box=1:boxcolor=black@0.4:boxborderw=6")
    return ",".join(parts)


def create_preview(reel_path: str, athlete_label: str = "") -> str:
    """
    Generate the Discover preview of an approved reel: the first `preview_seconds()` of it, scaled to
    PREVIEW_WIDTH, silent, with a watermark burned over the whole frame.

    Returns the path of the generated preview file (same dir, _preview suffix).
    """
    out = reel_path.replace(".mp4", "_preview.mp4")
    seconds = preview_seconds(probe_duration(reel_path))
    vf = f"scale={PREVIEW_WIDTH}:-2:flags=lanczos,{_preview_watermark_filter(athlete_label)}"
    cmd = [
        "ffmpeg", "-y", "-i", reel_path,
        "-t", f"{seconds:.2f}",
        "-vf", vf,
        "-an",
        "-c:v", "libx264", "-crf", "27", "-preset", "fast", "-pix_fmt", "yuv420p",
        "-movflags", "+faststart",
        out,
    ]
    result = subprocess.run(cmd, capture_output=True, timeout=300)
    if result.returncode != 0:
        raise RuntimeError(
            f"Preview generation failed: {result.stderr.decode(errors='replace')[:400]}"
        )
    return out


# ── ממשק ראשי ─────────────────────────────────────────────────────────────

def create_reel(video_path: str, events: list[dict], sport: str = "",
                athlete_label: str = "",
                _events_out: list | None = None) -> list[str]:
    """
    מקבל סרטון גולמי + events מ-Gemini.
    מחזיר רשימת ריל 9:16 מוכנים להעלאה (אחד או יותר אם ה-events עוברים את TARGET_REEL_MAX).
    _events_out: optional list; if provided, (reel_path, ordered_events) tuples are
    appended for each produced reel (enables the QA re-edit loop + per-reel metadata).
    """
    print(f"\n🎬 Creating reel from '{Path(video_path).name}' ({len(events)} event(s))")

    # 1. בדיקת fps + רזולוציה (לפני partition כדי שנדע את הfactor הנכון)
    src_info   = _get_source_info(video_path)
    # Sanitize before everything: drops hallucinated timestamps and deduplicates
    # overlapping moments so partitioning + clip cutting work on clean input.
    events     = _sanitize_events(events, video_path)
    if not events:
        print(f"⚠️ '{Path(video_path).name}': all events invalid after sanitization — skipping")
        return []
    session_peak = max((ev.get("score", 7) for ev in events), default=7)
    source_fps = src_info["fps"]
    slowmo     = src_info["can_slowmo"]
    slowmo_any = slowmo or (config.SLOWMO_INTERPOLATE
                            and source_fps >= SLOWMO_INTERP_FPS_MIN)
    reel_fps   = 60 if source_fps >= 50 else 30
    if slowmo:
        print(f"🐢 Source {source_fps:.0f}fps — native slow-mo enabled")
    elif slowmo_any:
        print(f"🐢 Source {source_fps:.0f}fps — interpolated slow-mo (optical flow)")
    else:
        print(f"⚡ Source {source_fps:.0f}fps — slow-mo skipped (below {SLOWMO_INTERP_FPS_MIN}fps)")
    if src_info["zoom_headroom"] >= ZOOM_MIN_HEADROOM:
        print(f"🔍 Source {src_info['width']}×{src_info['height']} — zoom headroom ×{src_info['zoom_headroom']:.1f}")
    if src_info.get("height", 1080) < config.MIN_SOURCE_HEIGHT:
        print(f"⚠️ Source {src_info.get('height')}p below {config.MIN_SOURCE_HEIGHT}p quality floor — basic framing only")

    # 2. פיצול events לפרטישנים (כל פרטישן ≤ TARGET_REEL_MAX שניות)
    partitions = _partition_events(events, slowmo_any)
    if len(partitions) > 1:
        print(f"📦 {len(events)} events → {len(partitions)} reels (≤{TARGET_REEL_MAX}s each)")

    sport_tag = f"_{sport}" if sport else ""
    reels: list[str] = []

    for part_idx, part_events in enumerate(partitions):
        # 3. סדר נרטיבי לכל פרטישן
        ordered = _narrative_order(part_events)
        order_log = " → ".join(f"{e['type']}({e['score']})" for e in ordered)
        print(f"📋 Reel {part_idx + 1}/{len(partitions)} narrative: {order_log}")
        for _i, _ev in enumerate(ordered):
            _desc = str(_ev.get("description", ""))[:80]
            _sm   = "🐢slow" if _ev.get("edit", {}).get("slowmo") else ""
            _zm   = f"×{_ev.get('edit',{}).get('zoom',1.0):.1f}zoom" if _ev.get("edit", {}).get("zoom", 1.0) > 1.05 else ""
            print(f"   [{_i+1}] score={_ev.get('score','?')} {_ev.get('type','?')} "
                  f"{_ev.get('start',0):.1f}→{_ev.get('end',0):.1f}s {_sm}{_zm} — {_desc}")

        # Single-clip reel: cap the climax at 15s for tighter pacing.
        # The cap value is passed through the event dict so cut_clip() can honour it.
        if len(part_events) == 1:
            ordered[-1] = {**ordered[-1], "_cap_dur": 15.0}

        # Teaser loop: prepend a 2.5s flash of the climax as the very first clip.
        # The flash must show the PEAK of the climax — not its start: events open
        # with 1-2s of buildup, and a buildup-only teaser is exactly the kind of
        # "2 seconds of nothing" that kills the hook. Sample around the 65% mark
        # (same peak center the slowmo ramp uses).
        # Single-clip: flash from the near-end of the capped climax so the loop
        # point is seamless — end of reel and teaser show identical content.
        _climax_ev      = ordered[-1]
        _preview_dur    = 2.5
        _climax_src_dur = _climax_ev["end"] - _climax_ev["start"]
        from pipeline.performance_reel_policy import should_prepend_teaser
        if should_prepend_teaser(ordered) and _climax_src_dur > _preview_dur + 2.0:
            if len(ordered) >= 2:
                _peak_t        = _climax_ev["start"] + _climax_src_dur * 0.65
                _preview_start = min(_peak_t - _preview_dur / 2,
                                     _climax_ev["end"] - _preview_dur)
                _preview_start = max(_preview_start, _climax_ev["start"])
            else:
                _cap           = float(_climax_ev.get("_cap_dur", _climax_src_dur))
                _eff_end       = _climax_ev["start"] + min(_climax_src_dur, _cap)
                _preview_start = _eff_end - _preview_dur
            _preview_ev = {
                **_climax_ev,
                "start":   _preview_start,
                "end":     _preview_start + _preview_dur,
                "_teaser": True,  # intentional cold-open duplicate — QA loop must not treat as defect
                "edit": {
                    **(_climax_ev.get("edit") or {}),
                    "slowmo":         False,
                    "focus":          "full",
                    "zoom":           1.0,
                    "transition_out": "cut",
                },
            }
            ordered = [_preview_ev] + ordered

        event_transitions = [ev.get("edit", {}).get("transition_out", "slide") for ev in ordered]
        # "zoom" transition only makes sense on the penultimate clip (builds to climax)
        _n = len(ordered)
        _has_zoom = "zoom" in event_transitions
        event_transitions = [
            t if (t != "zoom" or i == _n - 2) else "slide"
            for i, t in enumerate(event_transitions)
        ]
        if _has_zoom and _n >= 3:
            event_transitions[_n - 2] = "zoom"

        suffix    = f"_p{part_idx + 1}" if len(partitions) > 1 else ""
        reel_stem = f"REEL_{Path(video_path).stem}{sport_tag}{suffix}"
        reel_path = os.path.join(config.TMP_DIR, f"{reel_stem}.mp4")

        # OPT-07: Real render cache pre-check for single-source reel
        from pipeline.render_qa_cache import compute_render_signature, get_cached_render, put_cached_render
        _single_app = [{"path": video_path, "events": [{k: v for k, v in _ev.items() if k != "_src"} for _ev in ordered]}]
        _single_render_sig = compute_render_signature(
            _single_app,
            sport=sport,
            athlete_label=athlete_label,
            ffmpeg_params=_render_cache_params(reel_fps),
        )
        _single_hit, _single_cached_events = get_cached_render(_single_render_sig, reel_path)
        if _single_hit and _single_cached_events is not None and _valid_cached_reel(reel_path, reel_fps):
            print(f"♻️  Render cache hit for '{reel_stem}.mp4' (sig={_single_render_sig[:12]}) — skipping FFmpeg render")
            reels.append(reel_path)
            if _events_out is not None:
                _events_out.append((reel_path, _single_cached_events))
            continue

        # 4. חיתוך קליפים במקביל
        idx_base   = part_idx * 50 + 1
        clip_paths = []
        with ThreadPoolExecutor(max_workers=config.MAX_CUT_WORKERS) as pool:
            future_map = {
                pool.submit(_cut_clip_with_qa, video_path, ev, idx_base + i,
                            slowmo, sport, src_info, session_peak, reel_fps): i
                for i, ev in enumerate(ordered)
            }
            results: dict[int, str] = {}
            for fut, i in future_map.items():
                clip = fut.result()
                if clip:
                    results[i] = clip
                else:
                    print(f"⚠️ Event {i} ({ordered[i].get('type')}) skipped")
        successful_indices = sorted(results)
        clip_paths = [results[i] for i in successful_indices]
        rendered_transitions = [event_transitions[i] for i in successful_indices]
        rendered_events = _events_with_rendered_timeline(
            [ordered[i] for i in successful_indices],
            clip_paths,
            rendered_transitions,
        )

        if not clip_paths:
            label = athlete_label or "unknown athlete"
            logger.warning("⚠️ '%s': all clips failed to cut — no reel produced", label)
            print(f"❌ No clips produced for '{label}' — reel skipped (check event timestamps)")
            continue

        # 5. compilation
        suffix    = f"_p{part_idx + 1}" if len(partitions) > 1 else ""
        reel_stem = f"REEL_{Path(video_path).stem}{sport_tag}{suffix}"
        reel_path = os.path.join(config.TMP_DIR, f"{reel_stem}.mp4")

        # Silent-only output: do not duplicate cut clips for legacy beat-sync music.
        try:
            reel_clean = compile_reel(clip_paths, config.LOGO_PATH, reel_path,
                                      sport=sport, athlete_label=athlete_label,
                                      transitions=rendered_transitions, fps=reel_fps)
            if reel_clean:
                reels.append(reel_clean)
                if _events_out is not None:
                    _events_out.append((reel_clean, rendered_events))
                put_cached_render(_single_render_sig, reel_clean, rendered_events)

        finally:
            for p in clip_paths:
                try: os.remove(p)
                except OSError: pass

    return reels
