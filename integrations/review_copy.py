"""The light copy of a draft that the operator watches on the review screen.

A draft is a 4K master of 50 to 110 megabits per second: no ordinary connection plays that without stops. The copy is a
720p file that starts at once. The draft itself is unchanged, and it is what gets approved and delivered.
"""
from __future__ import annotations

import logging
import os
import subprocess
import tempfile

logger = logging.getLogger(__name__)


def key_for(draft_name: str, draft_bytes: int) -> str:
    """The size ties a copy to its draft: a replaced draft never shows the old copy. Same rule in web-api r2-storage.ts."""
    return f"previews/review/{draft_bytes}_{draft_name}"


def encode(draft_path: str, out: str) -> None:
    subprocess.run(
        ["ffmpeg", "-v", "error", "-y", "-i", draft_path, "-vf", "scale='if(gt(iw,ih),-2,min(iw,720))':'if(gt(iw,ih),min(ih,720),-2)'",
         "-c:v", "libx264", "-preset", "veryfast", "-crf", "24", "-maxrate", "2500k", "-bufsize", "5000k",
         "-pix_fmt", "yuv420p", "-g", "60", "-c:a", "aac", "-b:a", "128k", "-movflags", "+faststart", out],
        check=True, capture_output=True, timeout=600)


def publish(draft_path: str, draft_name: str) -> str | None:
    """Store the copy. It is a convenience, so a failure leaves the draft to be watched at full size."""
    from integrations import r2_storage
    try:
        with tempfile.TemporaryDirectory() as tmp:
            out = os.path.join(tmp, "copy.mp4")
            encode(draft_path, out)
            key = key_for(draft_name, os.path.getsize(draft_path))
            r2_storage.upload_object(out, key, "video/mp4")
            return key
    except Exception as exc:  # noqa: BLE001
        detail = getattr(exc, "stderr", None) or str(exc).encode()
        logger.warning("No review copy for %s: %s", draft_name, detail.decode(errors="replace")[-300:])
        return None
