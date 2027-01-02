"""Rides whose reel could not be rendered. Their sources stay waiting: a failed render is not a processed video."""
from __future__ import annotations

import logging

logger = logging.getLogger(__name__)
last_error: str = ""
_errors = 0
_failed: set[tuple[str, str]] = set()
_rendered: set[tuple[str, str]] = set()


def note(returncode: int | None, detail: str = "") -> None:
    """Called where ffmpeg ends without a result. A negative code means that the system killed it."""
    global last_error, _errors
    _errors += 1
    if returncode is not None and returncode < 0:
        last_error = f"ffmpeg was killed (signal {-returncode}), most likely because memory ran out"
    else:
        last_error = last_error or f"ffmpeg ended with {returncode}: {detail[-200:]}".strip()
    logger.error("Render failed: %s", last_error)


def count() -> int:
    return _errors


def record(appearances: list[dict], athlete: str, reels: list, errors_before: int) -> None:
    keys = {(str(a.get("path")), str(athlete)) for a in appearances or [] if isinstance(a, dict)}
    if reels:
        _rendered.update(keys)
    elif _errors > errors_before:
        _failed.update(keys)


def sources() -> set[str]:
    return {path for path, _ in _failed - _rendered}
