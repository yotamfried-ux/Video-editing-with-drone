#!/usr/bin/env python3
"""A ride whose athlete cannot be told apart is taken out of the reel, and the rest of the reel is judged without it.

A real run (4 rides of one surfer, one of them with ambiguous tracking) re-rendered the reel without the ambiguous
ride, but final QA, the gates and the manifest kept the events of the first render. The clean 3-ride reel was then
blocked with PRIMARY_ACTOR_UNCLEAR for a ride it did not contain.

Drives the production bootstrap stack, the real compile/QA wiring and real ffmpeg; only the QA model is replaced.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def fail(msg: str) -> None:
    raise SystemExit(f"quarantined clip contract FAILED: {msg}")


def main() -> int:
    with tempfile.TemporaryDirectory(prefix="quarantine-") as tmp:
        os.environ.update({"TMP_DIR": tmp, "SPORTREEL_REQUIRE_EXPLICIT_SCOPE": "1", "SPORTREEL_EXPORT_EDL": "1",
                           "PUBLISHABLE_REEL_MANIFEST_FILE": os.path.join(tmp, "manifest.json"),
                           "PENDING_UPLOADS_DIR": os.path.join(tmp, "pending")})
        import config

        config.TMP_DIR = tmp
        sources = []
        for index in range(3):
            path = os.path.join(tmp, f"DJI_202607201{index}0000_010{index}_D.MP4")
            subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i",
                            f"testsrc2=size=1280x720:rate=30:duration=5,hue=h={index * 90}", "-c:v", "libx264",
                            "-preset", "ultrafast", "-g", "30", "-pix_fmt", "yuv420p", path], check=True)
            sources.append(path)
        from pipeline import bootstrap

        bootstrap.install_pre_orchestrator_patches()
        import pipeline.orchestrator as orchestrator
        if hasattr(bootstrap, "install_post_orchestrator_patches"):
            bootstrap.install_post_orchestrator_patches()
        from pipeline.stages import analyzer

        judged: list[tuple[str, str]] = []

        def qa(reel, *_args, **kwargs):
            judged.append((reel, str(kwargs.get("athlete_label", ""))))
            from pipeline.publishable_pending_scope import current_scope_token
            from pipeline.publishable_qa_evidence import record_qa_result

            result = {"verdict": "PASS", "engagement_score": 80, "deliverable_score": 80, "gate_score": 80,
                      "defects": [], "technical": {"pass": True, "issues": []}, "content": {}, "overall": "ok"}
            if current_scope_token():
                record_qa_result(reel, result, invocation_token=current_scope_token())
            return result

        analyzer.qa_check_reel = qa
        uploads: list[tuple[str, float]] = []
        import pipeline.context_qa_gate as context_gate
        import pipeline.publishable_reel_policy as policy

        def duration_of(path):
            return float(json.loads(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of",
                                                    "json", path], capture_output=True, text=True, check=True).stdout)["format"]["duration"])

        context_gate._ledger_assign = lambda _cluster, _part, _music, name, *_rest: name
        context_gate._ledger_upload = lambda _orch, path, name: uploads.append((name, duration_of(path)))
        orchestrator._write_status = lambda *_a, **_k: None
        orchestrator._record_draft_sources = lambda *_a, **_k: None
        blocked: list[list[str]] = []
        policy.mark_qa_gate_blocked = lambda _path, reasons: blocked.append(list(reasons)) or True

        def event(index, **extra):
            return {"event_id": f"ride{index}", "type": "wave_catch", "description": "rides a wave", "start": 0.4,
                    "end": 4.4, "score": 8, "crop_x": 0.5, "crop_y": 0.5, "timing_precise": True, "edit": {},
                    "target_track_id": str(index), "track_id": str(index), "primary_actor_clear": True,
                    "primary_actor_confidence": 0.95, "identity_continuity": "stable", "primary_athlete_centered": True,
                    "visible_ratio": 1.0,
                    "perception_evidence_status": "tracker_sidecar", "perception_confidence": 0.9,
                    "bbox_xyxy": [560.0, 200.0, 720.0, 520.0], "perception_frame_width": 1280,
                    "perception_frame_height": 720, **extra}

        cluster = {"description": "surfer in red", "appearances": [
            {"path": sources[0], "person_id": "person_A", "events": [event(1)]},
            {"path": sources[1], "person_id": "person_A", "events": [event(2, actor_tracking_status="ambiguous", visible_track_ids=["2", "9"])]},
            {"path": sources[2], "person_id": "person_A", "events": [event(3)]}]}
        orchestrator._compile_clusters([cluster], "surfing", {})

        if len(uploads) != 1 or not 6.0 < uploads[0][1] < 10.5:
            fail(f"expected one reel with the two clear rides (about 8-10 s), got {uploads}")
        if not judged:
            fail("final QA did not see the reel")
        if os.path.basename(sources[1]) in judged[-1][1]:
            fail("final QA was told the reel contains the ride that was taken out")
        for reasons in blocked:
            if any("PRIMARY_ACTOR" in reason for reason in reasons):
                fail(f"the reel is blocked for a ride it does not contain: {reasons}")
    print("quarantined clip contract ok: the reel is rendered, judged and recorded without the ambiguous ride")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
