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
