"""Keep a rendered reel until its replacement is known to be good.

A re-render of the same athlete's reel gets the same file name whenever the first clip is unchanged, so it overwrites
the reel it is meant to replace. "Keep the previous reel" is only true if that file was put aside first.
"""
from __future__ import annotations

import os

_SUFFIX = ".previous"


def set_aside(paths: list[str]) -> list[str]:
    """Move the existing files out of the way and return the ones that can be restored."""
    kept = []
    for path in paths:
        if path and os.path.exists(path):
            os.replace(path, path + _SUFFIX)
            kept.append(path)
    return kept


def restore(paths: list[str]) -> None:
    for path in paths:
        if os.path.exists(path + _SUFFIX):
            os.replace(path + _SUFFIX, path)


def discard(paths: list[str]) -> None:
    for path in paths:
        try:
            os.remove(path + _SUFFIX)
        except OSError:
            pass
