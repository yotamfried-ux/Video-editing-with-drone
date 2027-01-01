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
from typing import Any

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
    try:
        data = json.loads(raw[raw.index("{"):raw.rindex("}") + 1])
    except (ValueError, AttributeError):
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
