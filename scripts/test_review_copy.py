#!/usr/bin/env python3
"""A draft is stored unchanged, with a light copy that plays over an ordinary connection (real ffmpeg, local S3 server)."""
from __future__ import annotations

import json
import logging
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "scripts")]
PORT = 5597
os.environ.update({
    "STORAGE_BACKEND": "r2", "R2_BUCKET": "review-copy", "R2_ENDPOINT_URL": f"http://127.0.0.1:{PORT}",
    "R2_ACCESS_KEY_ID": "test", "R2_SECRET_ACCESS_KEY": "test", "AWS_DEFAULT_REGION": "us-east-1", "R2_MAX_ATTEMPTS": "1"})


def make(path: str, size: str, *extra: str) -> None:
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"testsrc2=s={size}:r=30:d=3,noise=alls=40:allf=t", *extra,
                    "-c:v", "libx264", "-preset", "ultrafast", "-b:v", "60M", "-pix_fmt", "yuv420p", path], check=True)


def probe(path: str) -> dict:
    out = subprocess.run(["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", path],
                         check=True, capture_output=True, text=True).stdout
    return json.loads(out)


def main() -> int:
    from moto.server import ThreadedMotoServer
    logging.getLogger("werkzeug").setLevel(logging.ERROR)
    import integrations.r2_storage as r2
    import integrations.reel_store as reel_store
    import make_review_copies
    reel_store.revoke_draft_publishability = lambda key, *a, **k: None
    server = ThreadedMotoServer(port=PORT, verbose=False)
    server.start()
    try:
        r2._client().create_bucket(Bucket="review-copy")
        stored = lambda prefix: {o["Key"]: o["Size"] for o in r2.list_objects(prefix)}  # noqa: E731
        with tempfile.TemporaryDirectory() as tmp:
            reel, back = f"{tmp}/reel.mp4", f"{tmp}/back.mp4"
            make(reel, "2160x3840")
            size = os.path.getsize(reel)
            r2.upload_draft(reel, "DRAFT_a b_1.mp4")
            copy = f"previews/review/{size}_DRAFT_a b_1.mp4"
            assert stored("review/") == {"review/DRAFT_a b_1.mp4": size} and list(stored("previews/")) == [copy]
            r2.download_object(copy, back)
            info = probe(back)
            video = info["streams"][0]
            assert (video["width"], video["height"], video["codec_name"]) == (720, 1280, "h264")
            assert abs(float(info["format"]["duration"]) - 3) < 0.1
            assert os.path.getsize(back) * 8 / 3 < 4_500_000, "too heavy to stream"
            data = Path(back).read_bytes()
            assert data.index(b"moov") < data.index(b"mdat"), "playback would wait for the end of the file"
            print("ok the draft is unchanged and its copy is light and starts at once")

            make(reel, "320x568")  # replaces the draft; smaller than the copy's size, so it is not enlarged
            r2.upload_draft(reel, "DRAFT_a b_1.mp4")
            r2.download_object(f"previews/review/{os.path.getsize(reel)}_DRAFT_a b_1.mp4", back)
            assert probe(back)["streams"][0]["width"] == 320
            print("ok a replaced draft has a copy of its own")

            broken = Path(tmp) / "broken.mp4"
            broken.write_bytes(b"not a video")
            r2.upload_draft(str(broken), "broken.mp4")
            assert "review/broken.mp4" in stored("review/") and not any("broken" in key for key in stored("previews/"))
            print("ok a failed copy does not lose the draft")

            r2.delete_object("review/broken.mp4")
            r2.upload_object(reel, "review/old.mp4", "video/mp4")
            before = stored("review/")
            assert make_review_copies.main() == 0
            assert f"previews/review/{os.path.getsize(reel)}_old.mp4" in stored("previews/") and stored("review/") == before
            print("ok drafts without a copy get one")
    finally:
        server.stop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
