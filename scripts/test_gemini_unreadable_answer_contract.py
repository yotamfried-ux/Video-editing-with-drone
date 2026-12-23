#!/usr/bin/env python3
"""A cut-off or failed Gemini answer must not silently lose footage (13-clip rehearsal with injected API faults).

* One truncated analysis answer made the source "0 persons": two clips vanished and the run reported no failure.
* One 503 or truncated answer in the action check withheld a good reel as action_uncertain.
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from pipeline.stages import analyzer  # noqa: E402

GOOD = json.dumps({"activity": "surfing", "persons": []})


class ServerError(Exception):
    pass


class TransportError(Exception):
    pass


class RemoteProtocolError(TransportError):
    """Same names as httpx: "Server disconnected without sending a response." ended a real call without a retry."""


def check(cond: bool, message: str) -> None:
    if not cond:
        raise SystemExit(message)


def scripted(answers: list):
    calls = []

    def call(*_a, **_k):
        answer = answers[len(calls)]
        calls.append(answer)
        if isinstance(answer, Exception):
            raise answer
        return answer
    return call, calls


def main() -> int:
    analyzer.time = SimpleNamespace(sleep=lambda _s: None, time=analyzer.time.time)
    for answers, expected, used in (
        ([GOOD], GOOD, 1),
        ([ServerError("503 UNAVAILABLE"), GOOD], GOOD, 2),
        ([RemoteProtocolError("Server disconnected without sending a response."), GOOD], GOOD, 2),
        ([GOOD[:20], GOOD], GOOD, 2),
        (["", GOOD], GOOD, 2),
        ([GOOD[:20], GOOD[:10]], GOOD[:10], 2),
        (['{"frames": "unusable"}'], '{"frames": "unusable"}', 1),
    ):
        call, calls = scripted(answers)
        check(analyzer.ask_for_json(call) == expected and len(calls) == used, f"ask_for_json {answers} -> {calls}")

    from integrations import llm_cache, llm_cost

    def a_caller() -> str:  # the budget phase follows the label, so the helper must not hide who asked
        return analyzer.ask_for_json(lambda: llm_cost.caller_label() + GOOD)
    check("a_caller" in a_caller(), f"cost label names the helper: {a_caller()[:60]}")
    llm_cache.get = lambda *_a, **_k: None
    llm_cache.put = lambda *_a, **_k: None
    with tempfile.TemporaryDirectory() as tmp:
        clip = os.path.join(tmp, "clip.mp4")
        Path(clip).write_bytes(b"clip")
        analyzer._chunk_video = lambda path: [path]
        analyzer._make_proxy = lambda path: None
        analyzer._upload_video = lambda path: object()
        analyzer._delete_video = lambda vf: None
        analyzer._gemini_call_session, calls = scripted([GOOD[:20], GOOD])
        check(analyzer.analyze_session(clip)["activity"] == "surfing" and len(calls) == 2, "a cut-off analysis is asked again")
        analyzer._gemini_call_session, calls = scripted([GOOD[:20], GOOD[:20]])
        try:
            analyzer.analyze_session(clip)
        except RuntimeError as exc:
            check("unreadable JSON" in str(exc) and len(calls) == 2, f"unexpected failure: {exc}")
        else:
            raise SystemExit("an unreadable analysis must fail the source, not report an empty one")
    print("PASS: unreadable and failed Gemini answers are asked again, and never read as an empty clip")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
