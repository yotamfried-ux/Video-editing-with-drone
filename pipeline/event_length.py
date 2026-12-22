"""How long an action the analyzer reported really is, for the minimum-length rule (config.MIN_EVENT_SEC)."""
from __future__ import annotations

# The analyzer looks at about one frame per second. A start within the first second of the footage it was given means
# the action was already running, which is also when the cut opens on the first recorded frame
# (complete_action_window_policy.SOURCE_START_SNAP_SEC).
OPENING_SEC = 1.0


def action_length(start: float, end: float) -> float:
    """Seconds from the action's start to its end; an action running when the footage opens counts from its opening.

    A ride filmed from 0.0 to 5.2 s was reported as 0.5-5.2 s and dropped as shorter than 5 s, so its athlete got no reel.
    """
    start, end = float(start), float(end)
    return end - (0.0 if 0.0 <= start <= OPENING_SEC else start)


# The cut opens on the build-up the analyzer reported, at most this long before the action's start
# (complete_action_window_policy.SETUP_LEAD_IN_MAX_SEC).
BUILD_UP_MAX_SEC = 2.0
# A ride the camera cut (it touches the first or last frame of the recording) is short because the recording is, so
# it needs only this much of itself. The window takes the missing time from the footage next to it
# (chunk_timeline_runtime._widen_at_recording_edge).
MIN_RECORDING_EDGE_RIDE_SEC = 2.5
RECORDING_EDGE_SEC = 0.5


def _seconds(value: object) -> float | None:
    try:
        return float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None


def active_source_duration() -> float | None:
    """Length of the recording being analysed now, or None outside an analysis."""
    try:
        from pipeline.chunk_timeline_runtime import _ACTIVE_SOURCE
        active = _ACTIVE_SOURCE.get()
        duration = _seconds(active[1]) if active is not None and len(active) >= 2 else None
        return duration if duration is not None and duration > 0 else None
    except Exception:
        return None


def is_fragment(start: float, end: float, min_event_sec: float, *, setup_start: object = None,
                source_duration: float | None = None) -> bool:
    """True when an event is too short to be an action. The one rule for every stage that drops short events.

    Measured on what the cut shows: from the reported build-up (a 4.5 s ride with its paddle-in is a 6 s clip; 0152
    was lost to this), and with a lower bound for a ride the recording itself cut short.
    """
    start, end = float(start), float(end)
    length = action_length(start, end)
    setup = _seconds(setup_start)
    if setup is not None and 0.0 <= setup < start and end > start:
        length = max(length, end - max(setup, start - BUILD_UP_MAX_SEC))
    if length >= min_event_sec:
        return False
    duration = source_duration if source_duration is not None else active_source_duration()
    at_edge = duration is not None and duration >= 4.0 and end <= duration + RECORDING_EDGE_SEC \
        and (start <= RECORDING_EDGE_SEC or duration - end <= RECORDING_EDGE_SEC)
    return not (at_edge and end - start >= MIN_RECORDING_EDGE_RIDE_SEC)
