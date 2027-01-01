#!/usr/bin/env python3
"""Every upload takes the same path, and videos without a ride are a result, not a failed run."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def test_videos_without_a_ride_are_a_result_and_a_lost_video_is_not() -> None:
    from unittest.mock import patch

    from pipeline import orchestrator as o
    videos = [{"id": n, "name": f"{n}.mp4", "size": "150000000"} for n in "ab"]
    assert o._classify_input(videos[:1]) == o._classify_input(videos), "one large video must take the same path as several"
    for analysed, expected in ((2, True), (1, False)):
        found = [{"path": f"/nonexistent/{v['name']}", "meta": v, "analysis": {"activity": "surfing", "persons": []}}
                 for v in videos[:analysed]]
        o.no_rides = False
        with patch.object(o, "_download_one", lambda v: {"path": v["name"], "meta": v}), \
                patch.object(o, "_analyze_downloaded", lambda _: found), patch.object(o, "mark_as_processed"), \
                patch.object(o, "cluster_clips", lambda _: []):
            assert o._process_mixed_session(videos) == 0
        assert o.no_rides is expected, (analysed, o.no_rides)
    source = (ROOT / "scripts/run_tracked.py").read_text(encoding="utf-8")
    assert "if _orchestrator.no_rides:" in source


if __name__ == "__main__":
    test_videos_without_a_ride_are_a_result_and_a_lost_video_is_not()
    print("PASS one path for every upload, and no rides is a result")
