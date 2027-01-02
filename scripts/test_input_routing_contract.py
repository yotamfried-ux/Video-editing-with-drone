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


def test_a_source_that_could_not_be_rendered_stays_waiting() -> None:
    """Live run c5dc8ea0: every ffmpeg was killed for memory, no draft was made, and 28 videos were closed as processed."""
    from unittest.mock import patch

    from pipeline import orchestrator as o, quality_preserving_framing as framing, render_failures
    videos = [{"id": n, "name": f"{n}.mp4", "size": "150000000"} for n in "abc"]
    found = [{"path": f"/nonexistent/{v['name']}", "meta": v, "analysis": {"activity": "surfing", "persons": []}} for v in videos]

    def compile_all(clusters, *_):
        for cluster in clusters:
            o.compile_multi_source_reel(cluster["appearances"], athlete_label=cluster["description"])
        return 1

    def render(appearances, **_):
        path = appearances[0]["path"]
        if path.endswith("b.mp4"):
            render_failures.note(-9)     # both ways to render it were killed
            return []
        if path.endswith("c.mp4"):
            render_failures.note(-22)    # the first way failed, the second one worked
            return ["reel.mp4"]
        return []                        # the rules left nothing to show: a result
    closed = []
    with patch.object(o, "_download_one", lambda v: {"path": v["name"], "meta": v}), \
            patch.object(o, "_analyze_downloaded", lambda _: found), patch.object(o, "mark_as_processed", closed.append), \
            patch.object(o, "cluster_clips", lambda _: [{"appearances": [{"path": f["path"]}], "description": f["path"]} for f in found]), \
            patch.object(o, "keep_established_rides", lambda x: x), patch.object(o, "_raw_compile_multi_source_reel", render), \
            patch.object(o, "_compile_clusters", compile_all), patch.object(o, "_drain_and_flag", lambda _: None):
        assert o._process_mixed_session(videos) == 1
    assert closed == ["a", "c"], closed
    assert "memory" in render_failures.last_error
    assert "render_failures.note(completed.returncode" in Path(framing.__file__).read_text(encoding="utf-8")


def test_a_run_refuses_footage_that_it_cannot_hold() -> None:
    from pipeline.source_upload_dedup import _check_it_fits
    archive = [{"size": str(7_900_000_000)}]
    _check_it_fits(archive)  # a machine with a real disk
    _check_it_fits(archive, 32 * 1024 ** 3)
    try:
        _check_it_fits(archive, 8 * 1024 ** 3)
    except RuntimeError as refused:
        assert "smaller groups" in str(refused)
    else:
        raise AssertionError("8 GB of memory cannot hold 7.9 GB of footage")


if __name__ == "__main__":
    test_a_source_that_could_not_be_rendered_stays_waiting()
    test_a_run_refuses_footage_that_it_cannot_hold()
    test_videos_without_a_ride_are_a_result_and_a_lost_video_is_not()
    print("PASS one path for every upload, and no rides is a result")
