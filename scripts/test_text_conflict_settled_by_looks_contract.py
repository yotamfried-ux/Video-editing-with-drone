#!/usr/bin/env python3
"""The words of two descriptions do not take an athlete apart when the pictures answer the same question.

Site run a3d3acd6: the clustering model saw six rides of one athlete as one person. One ride was described as "dark
wetsuit top" and another as "t-shirt"; the rule on words called that a hard conflict and made six people of them.

T1  words conflict, every ride shows the same sleeves from close up -> the group stays whole.
T2  the sleeves really differ -> the group is not kept whole.
T3  the pictures show nothing certain, or cannot be read -> split as before.
T4  a board colour named differently needs the pair check in both orders: MATCH keeps, doubt splits.
T5  one ride that conflicts with all others leaves alone; the others stay together. A tie takes everyone apart.
T6  other hard conflicts (same recording, numbers) are never settled by looks.
T7  the pair check: one clearly different ride leaves, the others keep their group; two rides that differ part.
T9  a description without its first or last brace is read.
T8  the same two pictures are asked about once; a failed call is no answer.
"""
from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from pipeline import identity_evidence as ev  # noqa: E402
from pipeline import identity_looks  # noqa: E402
from pipeline import identity_pair_consensus as pc  # noqa: E402
from pipeline.stages import identity  # noqa: E402

WORDS = ("surfer in grey short-sleeve rashguard and dark boardshorts on red surfboard with teal bottom",
         "surfer in dark wetsuit top and dark shorts on bright red surfboard",
         "surfer in dark grey t-shirt and dark boardshorts on a red surfboard",
         "surfer in grey shirt and dark shorts on red surfboard",
         "surfer in grey t-shirt and dark shorts on red surfboard")
MATCH = json.dumps({"verdict": "MATCH", "matching_features": ["white logo on chest", "teal underside"],
                    "contradicting_features": [], "generic_only": False})
DIFFERENT = json.dumps({"verdict": "NO_MATCH", "matching_features": [], "contradicting_features": ["striped board"]})
DOUBT = json.dumps({"verdict": "UNCERTAIN", "matching_features": [], "contradicting_features": []})


def check(cond, msg):
    if not cond:
        raise SystemExit(f"FAIL {msg}")
    print("PASS " + msg)


def main() -> int:
    with tempfile.TemporaryDirectory() as tmp:
        def group(words, clip=None):
            apps = []
            for i, text in enumerate(words):
                thumb = Path(tmp) / f"{i}.jpg"
                thumb.write_bytes(b"sheet-%d" % i)
                apps.append({"path": f"DJI_{i}_D.MP4", "_clip_index": i if clip is None else clip, "_person_id": f"p{i}",
                             "_description": text, "thumbnail": str(thumb), "_sheet_crops": 6,
                             "events": [{"start": 1.0, "end": 8.0, "track_id": str(10001 + i)}]})
            return {"description": "male surfer in t-shirt on a red surfboard", "appearances": apps}

        def sizes(cluster, sleeves, answer=DOUBT):
            def describe(app):
                value = sleeves[int(app["_person_id"][1:])]
                return {"sleeves": value, "people_on_board": "one"} if value else None
            out = identity._split_impossible_clusters([cluster], describe=describe, ask=lambda prompt, images: answer)
            return sorted(len(c["appearances"]) for c in out)

        check(len(identity._split_impossible_clusters([group(WORDS)])) == 5, "the words alone still conflict (fixture)")
        check(sizes(group(WORDS), ["short"] * 5) == [5], "T1 same sleeves from close up: one athlete")
        check(sizes(group(WORDS), ["short", "long", "short", "short", "short"]) == [1, 4], "T2/T5 the long-sleeved ride leaves alone")
        check(sizes(group(WORDS), ["cannot_tell"] * 5) != [5], "T3 nothing certain: not kept whole")
        check(sizes(group(WORDS), [None] * 5) != [5], "T3 unreadable: not kept whole")
        unseen = ["short"] * 4 + [None]
        check(sizes(group(WORDS), unseen, MATCH) == [5], "T3 one ride without a description: the pair check answers")
        full = json.dumps({"sleeves": "short", "legs": "knee_length", "distinctive_marks": ["ankle leash"]}, indent=1)
        for cut in (full.replace("{", ""), full.replace("}", ""), "```json\n" + full.replace("{", "") + "\n```"):
            check((identity_looks.parse(cut) or {}).get("sleeves") == "short", "T9 a full answer without one brace is read")
        check(identity_looks.parse("I cannot see them") is None and identity_looks.parse('{"sleeves": "sho') is None, "T9 no answer stays none")
        check(sizes(group(WORDS[1:3]), ["long", "short"]) == [1, 1], "T5 a tie takes both apart")

        boards = ("surfer in grey t-shirt and dark shorts on white surfboard", "surfer in grey t-shirt and dark shorts on light blue surfboard")
        check(sizes(group(boards), ["short"] * 2, MATCH) == [2], "T4 board colour: the pair check says the same athlete")
        check(sizes(group(boards), ["short"] * 2, DOUBT) == [1, 1], "T4 board colour: doubt splits as before")
        both = (boards[0], "surfer in dark wetsuit top and dark shorts on light blue surfboard")
        check(sizes(group(both), ["short"] * 2, DOUBT) == [1, 1], "T4 same sleeves do not excuse another board colour")
        check(sizes(group(WORDS, clip=0), ["short"] * 5, MATCH) == [1] * 5, "T6 one recording shows several people")
        numbers = ("surfer with number 7 in a t-shirt on a red surfboard", "surfer with number 9 in a t-shirt on a red surfboard")
        check(sizes(group(numbers), ["short"] * 2, MATCH) == [1, 1], "T6 other numbers")

        def verify(count, different):
            def ask(prompt, images):
                pair = {int(i.decode().split("-")[1]) for i in images}
                return DIFFERENT if pair in different else MATCH
            out = pc.verify_multi_clusters([group(WORDS[:count])], ask=ask, split_to_singles=identity._split_cluster_to_singles)
            return sorted((len(c["appearances"]), ev.covers(c)) for c in out)

        check(verify(4, [{0, 1}, {0, 2}, {0, 3}]) == [(1, False), (3, True)], "T7 the different ride leaves, the others are confirmed")
        check(verify(2, [{0, 1}]) == [(1, False)] * 2, "T7 two different athletes part")
        check(verify(3, [{0, 2}]) == [(1, False)] * 3, "T7 nobody knows who the third belongs to: all part")
        answers = ["", DOUBT, MATCH, MATCH, "", "", ""]
        saved, identity._ask_about_images = identity._ask_about_images, lambda prompt, images: answers.pop(0)
        try:
            identity._PAIR_ANSWERS.clear()
            seen = [identity._consensus_ask(pc.M1_PROMPT, [b"a", b"b"]) for _ in range(3)]
            check(seen == [DOUBT] * 3, "T8 an unreadable answer is asked for again, an answer is kept")
            check(identity._consensus_ask(pc.M1_PROMPT, [b"b", b"a"]) == MATCH, "T8 the other image order is its own question")
            check(identity._consensus_ask("describe", [b"a"]) == MATCH, "T8 descriptions are always new looks")
            check(identity._consensus_ask(pc.M1_PROMPT, [b"c"]) == "" and not answers, "T8 three unreadable answers end the question")
        finally:
            identity._ask_about_images = saved
            identity._PAIR_ANSWERS.clear()
    print("text conflicts settled by looks: ok")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
