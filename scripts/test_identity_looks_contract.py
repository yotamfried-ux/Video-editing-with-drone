#!/usr/bin/env python3
"""Two surfers who look alike are told apart by blind descriptions; one surfer is never split by doubt."""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from pipeline import identity_evidence as ev  # noqa: E402
from pipeline import identity_looks as looks  # noqa: E402


def look(sleeves: str, people: str = "one", hair: str = "short") -> dict:
    return {"sleeves": sleeves, "people_on_board": people, "hair_length": hair}


def split(script: dict[str, list]) -> tuple[list[list[str]], int]:
    """Groups after the split and the number of descriptions; script gives each ride's answers in order."""
    calls = []

    def describe(app):
        calls.append(app["path"])
        return script[app["path"]][calls.count(app["path"]) - 1]

    clusters = [{"description": "x", "appearances": [{"path": p, "events": []} for p in script]}]
    out = looks.split_lookalikes(clusters, describe)
    out = looks.split_lookalikes(out, describe)      # the second pass of the identity stage reuses what is known
    return [[a["path"] for a in c["appearances"]] for c in out], len(calls)


def main() -> int:
    short, long, unknown = look("short"), look("long"), look(looks.UNKNOWN)
    # As measured on 0143 (short) and 0152 (long).
    assert split({"a": [short, short], "b": [long, long]}) == ([["a"], ["b"]], 4)
    assert split({"a": [short], "b": [short], "c": [short]}) == ([["a", "b", "c"]], 3), "one look each is enough when they agree"
    assert split({"a": [short, short], "b": [long, long], "c": [short, short]})[0] == [["a", "c"], ["b"]], "the others stay together"
    assert split({"a": [look("short"), look("short")], "b": [look("short", "two_or_more")] * 2})[0] == [["a"], ["b"]]
    # Doubt keeps a group together: a difference that is not repeated, no answer, or a term that changes with the light.
    assert split({"a": [short, short], "b": [long, short]})[0] == [["a", "b"]]
    assert split({"a": [short], "b": [None]})[0] == [["a", "b"]]
    assert split({"a": [short], "b": [unknown]})[0] == [["a", "b"]]
    assert split({"a": [look("none", hair="long")], "b": [look("none", hair="short")]})[0] == [["a", "b"]]
    # In a group that is mixed, a ride nobody could describe does not stay with a guess.
    assert split({"a": [short, short], "b": [long, long], "c": [None, None]})[0] == [["a"], ["b"], ["c"]]

    approved = {"appearances": [{"path": "a"}, {"path": "b"}], ev.EVIDENCE_KEY: {"method": ev.OPERATOR_REVIEW}}
    assert looks.split_lookalikes([approved], lambda app: 1 / 0) == [approved], "the owner's decision stands"

    assert looks.parse("no json") is None and looks.parse('{"sleeves": "rolled up"}')["sleeves"] == looks.UNKNOWN
    assert looks.describe_appearance({"path": "/nonexistent.mp4", "events": []}, lambda *_: 1 / 0) is None
    source = (Path(__file__).resolve().parents[1] / "pipeline/stages/identity.py").read_text(encoding="utf-8")
    assert source.count("clusters = _split_lookalikes(clusters)\n    clusters = _verify_multi_clusters(clusters)") == 2
    print("PASS lookalikes are told apart, doubt splits nobody")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
