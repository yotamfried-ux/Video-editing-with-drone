#!/usr/bin/env python3
"""When a QA re-edit is worse, fails or produces nothing, the reel that goes on is the previous FILE, not only its name.

A re-edit keeps the reel's file name when the first clip is unchanged, so it overwrote the reel it was compared with:
"keeping prior verified reel" then uploaded the rejected render under the kept reel's verdict.
"""
from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def check(ok: bool, msg: str) -> None:
    if not ok:
        raise SystemExit(f"re-edit rollback contract FAILED: {msg}")


def main() -> int:
    from pipeline import orchestrator
    from pipeline.stages import analyzer

    orchestrator._write_status = lambda *_a, **_k: None
    orchestrator._reedit_is_noop = lambda *_a: (False, "")
    orchestrator.config.QA_REEL_CHECK, orchestrator.config.QA_GATE, orchestrator.config.QA_MAX_RETRIES = True, True, 1
    events = [{"event_id": "a", "_src": "a.mp4", "start": 0.0, "end": 6.0},
              {"event_id": "b", "_src": "b.mp4", "start": 0.0, "end": 6.0},
              {"event_id": "c", "_src": "c.mp4", "start": 0.0, "end": 6.0}]
    repeat = {"type": "DUPLICATE_MOMENT", "severity": "critical", "at_seconds": 8, "note": "x"}

    def verdict(score, *defects):
        return {"verdict": "PASS" if not defects else "FAIL", "engagement_score": score, "deliverable_score": score,
                "defects": list(defects), "overall": ""}

    def run(second, produce=True, boom=False):
        with tempfile.TemporaryDirectory(prefix="rollback-") as tmp:
            reel = os.path.join(tmp, "MULTI_a.mp4")
            Path(reel).write_text("first render")
            answers = [verdict(60, repeat), second]
            analyzer.qa_check_reel = lambda *_a, **_k: answers.pop(0)
            orchestrator._apply_qa_fixes = lambda evs, _defects: (evs[:1], True)

            def recompile(fixed, out):
                Path(reel).write_text("re-edit")
                if boom:
                    raise RuntimeError("ffmpeg died after writing")
                if not produce:
                    return []
                out.append((reel, fixed))
                return [reel]

            final, by_reel, _flagged = orchestrator._raw_qa_gate([reel], [(reel, events)], "surfing", "x", recompile)
            left = sorted(os.listdir(tmp))
            return Path(final[0]).read_text(), len(by_reel[reel]), left

    worse = verdict(20, repeat, {**repeat, "type": "BAD_FRAMING"})
    check(run(worse) == ("first render", 3, ["MULTI_a.mp4"]), f"a worse re-edit is rolled back: {run(worse)}")
    check(run(worse, boom=True) == ("first render", 3, ["MULTI_a.mp4"]), "a re-edit that crashes leaves the previous reel")
    check(run(worse, produce=False) == ("first render", 3, ["MULTI_a.mp4"]), "a re-edit with no output leaves the previous reel")
    check(run(verdict(80)) == ("re-edit", 1, ["MULTI_a.mp4"]), f"a good re-edit replaces the reel: {run(verdict(80))}")
    print("re-edit rollback contract ok")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
