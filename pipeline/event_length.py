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
# A window that lost more than about a second below the usable minimum is not a few tenths short any more.
MAX_REFILL_SEC = 1.0
# A ride the camera cut (it touches the first or last frame of the recording) is short because the recording is, so
# it needs only this much of itself. The window takes the missing time from the footage next to it
# (chunk_timeline_runtime._widen_short_action).
MIN_RECORDING_EDGE_RIDE_SEC = 2.5
RECORDING_EDGE_SEC = 0.5
# The analyzer reports the same footage a little differently on every run, and either edge can be off by about a
# second. An action is certainly too short only when it stays under the minimum with both seconds added. The same 4.3 s
# ride was reported as 4.0 s in one run and 3.7 s in the next, and was dropped in the second.
REPORTING_SLACK_SEC = 2.0


def widen_to_minimum(start: float, end: float, duration: float, minimum: float) -> tuple[float, float]:
    """The window brought to `minimum` with the recorded footage around it, evenly where both sides have it."""
    minimum = min(duration, minimum)
    if end - start >= minimum:
        return start, end
    start = max(0.0, min(start - (minimum - (end - start)) / 2, duration - minimum))
    return start, start + minimum


def usable_window(start: float, end: float, total: float, minimum: float) -> tuple[float, float] | None:
    """The part of a window that can be cut from a recording of `total` seconds, or None when too little is left.

    A real action that a later stage trimmed by a few tenths gets them back from the footage around it. Times that
    run past the end of the recording were invented, so what is left of them is not filled up.
    """
    invented = end > total + RECORDING_EDGE_SEC
    end = min(end, total)
    if end - start >= minimum:
        return start, end
    if invented or end - start <= minimum - MAX_REFILL_SEC or total < minimum:
        return None
    return widen_to_minimum(start, end, total, minimum)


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
                source_duration: float | None = None, reporting_slack: float = REPORTING_SLACK_SEC) -> bool:
    """True when an event is too short to be an action. The one rule for every stage that drops short events.

    Measured on what the cut shows: from the reported build-up (a 4.5 s ride with its paddle-in is a 6 s clip; 0152
    was lost to this), allowing for how exactly the analyzer reports, and with a lower bound for a ride the recording itself
    cut short. `reporting_slack=0` asks whether the reported numbers themselves are too short.
    """
    start, end = float(start), float(end)
    length = action_length(start, end)
    if length >= min_event_sec or length > min_event_sec - reporting_slack + 1e-6:
        return False
    setup = _seconds(setup_start)
    if setup is not None and 0.0 <= setup < start and end > start:
        length = max(length, end - max(setup, start - BUILD_UP_MAX_SEC))
    if length >= min_event_sec:
        return False
    duration = source_duration if source_duration is not None else active_source_duration()
    at_edge = duration is not None and duration >= 4.0 and end <= duration + RECORDING_EDGE_SEC \
        and (start <= RECORDING_EDGE_SEC or duration - end <= RECORDING_EDGE_SEC)
    return not (at_edge and end - start >= MIN_RECORDING_EDGE_RIDE_SEC)
