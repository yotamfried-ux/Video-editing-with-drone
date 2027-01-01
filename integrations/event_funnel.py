"""Durable record of where events and athletes are lost between analysis and upload.

`record("sanitize_drop", source=name, reason="shorter_than_min", ...)` appends one JSON row to
$TMP_DIR/pipeline-debug/event_funnel.jsonl, flushed immediately so it survives a killed run. The run digest
(scripts/print_run_diagnostics.py) reads it to name the stage and reason for every athlete that ended without a reel.
Never raises: diagnostics must not affect the pipeline.
"""
from __future__ import annotations

import json
import logging
import os
import threading
import time
from typing import Any

logger = logging.getLogger(__name__)
_lock = threading.Lock()
_left_out: dict[str, str] = {}      # event_uid -> why this run left the event out of every reel


def _path() -> str:
    return os.path.join(os.getenv("TMP_DIR", "/tmp/dtor"), "pipeline-debug", "event_funnel.jsonl")


def record(stage: str, **meta: Any) -> None:
    try:
        os.makedirs(os.path.dirname(_path()), exist_ok=True)
        row = {"ts": round(time.time(), 3), "stage": stage, **meta}
        with _lock, open(_path(), "a", encoding="utf-8") as handle:
            handle.write(json.dumps(row, ensure_ascii=False, default=str) + "\n")
            handle.flush()
    except Exception as exc:
        logger.debug("event funnel append failed: %s", exc)


def record_compile(athlete: str, appearances: Any, reels: Any) -> None:
    """One row per compile call: how many events went in and how many reels came out for this athlete."""
    try:
        apps = [a for a in (appearances or []) if isinstance(a, dict)]
        record("cluster_compiled", athlete=str(athlete or ""), appearances=len(apps),
               events_in=sum(len(a.get("events") or []) for a in apps), reels_out=len(reels or []),
               sources=[os.path.basename(str(a.get("path", ""))) for a in apps])
    except Exception as exc:
        logger.debug("event funnel compile record failed: %s", exc)


def _windows(event: dict[str, Any]) -> list[list[float]]:
    """Every window this event was known by, because later stages move `start` and `end`."""
    origin = event.get("chunk_source_start") or 0.0
    analyzer = event.get("analyzer_window") if isinstance(event.get("analyzer_window"), dict) else {}
    pairs = [(event.get("start"), event.get("end")), (analyzer.get("start"), analyzer.get("end"))]
    try:
        pairs.append((float(origin) + float(event["chunk_local_start"]), float(origin) + float(event["chunk_local_end"])))
    except (KeyError, TypeError, ValueError):
        pass
    out: list[list[float]] = []
    for start, end in pairs:
        try:
            pair = [round(float(start), 3), round(float(end), 3)]
        except (TypeError, ValueError):
            continue
        if pair not in out:
            out.append(pair)
    return out


def record_left_out(source: Any, event: dict[str, Any], reason: str, *, person_id: Any = None,
                    detail: Any = None) -> None:
    """An analysed event is deliberately left out of every reel. EVERY stage that does this must call it: the
    decision audit reads these rows, and an athlete whose event vanishes without one fails the publishable gate."""
    if event.get("event_uid"):
        _left_out[str(event["event_uid"])] = reason
    try:
        record("event_left_out", source=os.path.basename(str(source or "")), reason=reason,
               person_id=str(person_id or event.get("person_id") or ""), event_uid=event.get("event_uid"),
               event_type=event.get("type"), windows=_windows(event), **({"detail": detail} if detail else {}))
    except Exception as exc:
        logger.debug("event funnel left-out record failed: %s", exc)


def all_left_out_reason(events: list[dict[str, Any]]) -> str | None:
    """Why an athlete has no reel, when every one of their events was deliberately left out; None if one just vanished."""
    reasons = [_left_out.get(str(event.get("event_uid") or "")) for event in events]
    return ";".join(sorted(set(reasons))) if reasons and all(reasons) else None  # type: ignore[arg-type]
