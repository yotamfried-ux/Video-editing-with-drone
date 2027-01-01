"""Core: what one athlete looks like, described without seeing anybody else.

A pair check that shows two lookalikes side by side and asks "the same person?" tends to find agreement: two surfers
with the same colours were called a match in both image orders (0143 and 0152). Here each person is described alone,
from large crops of their own track, in fixed terms. Comparing the descriptions is then plain logic.
"""
from __future__ import annotations

import json
import os
import subprocess
import tempfile
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Callable

CROPS = 6
TILE = 512
UNKNOWN = "cannot_tell"
# Terms that do not depend on light or on how a colour is named, each with its allowed values.
TERMS = {
    "sleeves": ("long", "short", "none", "bare_torso"),
    "legs": ("bare", "knee_length", "full_length"),
    "hair_length": ("short", "long"),
    "headwear": ("none", "cap_or_hat", "helmet", "hood"),
    "front_foot": ("left", "right"),
    "people_on_board": ("one", "two_or_more"),
}
PROMPT = (
    "The image is a sheet of crops of ONE tracked athlete in one drone recording, in time order. Other people may appear at "
    "the edges; describe only the person in the middle of the crops. Look at every crop before you answer, and answer "
    f"\"{UNKNOWN}\" whenever the crops do not show something clearly. Do not guess.\n"
    "sleeves: of the top. long = reaches the wrists, short = ends above the elbow, none = sleeveless, bare_torso = no top.\n"
    "legs: what covers them. knee_length = shorts, bare = swimwear above the thigh.\n"
    "front_foot: the foot nearer the nose of the board (or the front of the movement) while standing.\n"
    "Return ONLY JSON with these fields and values:\n"
    + "\n".join(f'  "{name}": {" | ".join((*values, UNKNOWN))}' for name, values in TERMS.items())
    + '\n  "top_color", "bottoms_color", "equipment_color": the main colour in one or two words, or "' + UNKNOWN + '"'
    '\n  "distinctive_marks": [logos, stripes, patterns, accessories that are clearly visible]'
)


def parse(raw: str) -> dict[str, Any] | None:
    """The description, with anything outside the fixed terms read as unknown; None when it is not an answer."""
    # A full answer sometimes comes without its first or last brace (probe 53179300420). Adding it invents nothing:
    # a term that is missing reads as unknown.
    text = str(raw or "").replace("```json", "").replace("```", "").strip()
    if text.startswith('"'):
        text = "{" + text
    if text.startswith("{") and not text.endswith("}"):
        text += "}"
    try:
        data = json.loads(text[text.index("{"):text.rindex("}") + 1])
    except ValueError:
        return None
    if not isinstance(data, dict):
        return None
    out: dict[str, Any] = {}
    for name, values in TERMS.items():
        value = str(data.get(name) or "").strip().lower()
        out[name] = value if value in values else UNKNOWN
    for name in ("top_color", "bottoms_color", "equipment_color"):
        out[name] = str(data.get(name) or UNKNOWN).strip().lower()[:40]
    marks = data.get("distinctive_marks")
    out["distinctive_marks"] = [str(m)[:80] for m in marks][:6] if isinstance(marks, list) else []
    return out


def sheet(video_path: str, events: list[dict[str, Any]], detections: list[Any]) -> bytes | None:
    """Large crops of the person's own track, in time order."""
    from PIL import Image

    from pipeline import runtime_quality as quality

    picks = quality._track_samples(events, detections, CROPS)
    if not picks:
        return None
    image = Image.new("RGB", (3 * TILE, (len(picks) + 2) // 3 * TILE), (24, 24, 24))
    with tempfile.TemporaryDirectory(prefix="looks-") as tmp:
        for i, det in enumerate(picks):
            x, y, w, h = quality._crop_box(det)
            path = os.path.join(tmp, f"{i}.png")
            subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-ss", f"{max(0.0, det.time_sec):.3f}", "-i",
                            video_path, "-frames:v", "1", "-vf", f"crop=iw*{w:.5f}:ih*{h:.5f}:iw*{x:.5f}:ih*{y:.5f},"
                            f"scale={TILE}:{TILE}:flags=lanczos", path], capture_output=True, timeout=60, check=True)
            if not os.path.exists(path):
                return None
            with Image.open(path) as crop:
                image.paste(crop.convert("RGB"), (i % 3 * TILE, i // 3 * TILE))
        out = os.path.join(tmp, "sheet.jpg")
        image.save(out, "JPEG", quality=92)
        with open(out, "rb") as handle:
            return handle.read()


# ------------------------------------------------------------------ telling lookalikes apart
# What light, distance and a turned body do not change. Measured on real rides (evaluation/qualification/
# RESULT-EXP-17-001.md): sleeves never differed between two rides of one athlete; hair length and the front foot did, so
# they separate nobody.
SEPARATING = ("sleeves", "people_on_board")
LOOKS_KEY = "_looks"


def _agreed(looks: list[dict[str, Any] | None], term: str) -> str | None:
    values = {(look or {}).get(term, UNKNOWN) for look in looks}
    return values.pop() if len(values) == 1 and UNKNOWN not in values else None


def look(apps: list[dict[str, Any]], count: int, describe: Callable[[dict[str, Any]], dict[str, Any] | None]) -> None:
    missing = [app for app in apps if len(app.get(LOOKS_KEY) or []) < count]
    if missing:
        with ThreadPoolExecutor(4) as pool:
            for app, seen in zip(missing, pool.map(describe, missing)):
                app[LOOKS_KEY] = [*(app.get(LOOKS_KEY) or []), seen]


def same_clothing(a: dict[str, Any], b: dict[str, Any]) -> bool | None:
    """True: both rides clearly show the same sleeves. False: other sleeves or legs. None: not seen clearly."""
    def one(app: dict[str, Any], term: str) -> str | None:
        return _agreed((app.get(LOOKS_KEY) or [None])[:1], term)

    if any(len({one(a, term), one(b, term)} - {None}) > 1 for term in ("sleeves", "legs")):
        return False
    return True if one(a, "sleeves") and one(b, "sleeves") else None


def split_lookalikes(clusters: list[dict[str, Any]], describe: Callable[[dict[str, Any]], dict[str, Any] | None]) -> list[dict[str, Any]]:
    """Take a group apart when its rides show different people.

    Every ride of a group of two or more is described once. Only when two descriptions differ in a separating term are
    the rides described again, and only a difference that both looks confirm counts. Rides that agree stay together;
    a ride without a confirmed description leaves a group that turned out to be mixed. Doubt never splits a group: it
    goes on to the pair check as before. An owner's decision is not touched.
    """
    from pipeline import identity_evidence as ev

    out: list[dict[str, Any]] = []
    for cluster in clusters:
        apps = list(cluster.get("appearances") or [])
        if len(apps) < 2 or (cluster.get(ev.EVIDENCE_KEY) or {}).get("method") == ev.OPERATOR_REVIEW:
            out.append(cluster)
            continue
        look(apps, 1, describe)
        if all(len({v for app in apps if (v := _agreed(app[LOOKS_KEY][:1], term))}) < 2 for term in SEPARATING):
            out.append(cluster)
            continue
        look(apps, 2, describe)
        labels = [tuple(_agreed(app[LOOKS_KEY], term) for term in SEPARATING) for app in apps]
        if all(len({label[i] for label in labels if label[i]}) < 2 for i in range(len(SEPARATING))):
            out.append(cluster)
            continue
        groups: dict[Any, list[dict[str, Any]]] = {}
        for i, (app, label) in enumerate(zip(apps, labels)):
            groups.setdefault(label if label[0] else i, []).append(app)
        print(f"  👕 '{str(cluster.get('description', '?'))[:40]}' shows {len(groups)} different looks: taken apart")
        for members in groups.values():
            part = ev.clear({**cluster, "appearances": members})
            part["description"] = members[0].get("_description") or cluster.get("description", "unknown athlete")
            out.append(part)
    return out


def describe_appearance(app: dict[str, Any], ask: Callable[[str, list[bytes]], str]) -> dict[str, Any] | None:
    """One blind description of a ride. None (nothing known) on any error, so a failure never separates anybody."""
    from pipeline import runtime_quality as quality

    try:
        image = sheet(app["path"], app.get("events") or [], quality._load_detections(app["path"]))
        if image is None:
            return None
        return parse(ask(PROMPT, [image])) or parse(ask(PROMPT, [image]))      # an unreadable answer is asked for once more
    except Exception as exc:  # noqa: BLE001
        print(f"  ⚠️ description of a ride failed: {type(exc).__name__}")
        return None
