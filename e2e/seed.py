#!/usr/bin/env python3
"""Fill the local test database and the fake R2 bucket with what the browser journeys need.

Refuses anything that is not a local "_test" database and a local storage address.
"""
from __future__ import annotations

import json
import os
import subprocess
import tempfile
from pathlib import Path
from urllib.parse import urlparse

import boto3
import psycopg
from botocore.config import Config

DATABASE_URL = os.environ["DATABASE_URL"]
ENDPOINT = os.environ["R2_ENDPOINT_URL"]
BUCKET = os.environ["R2_BUCKET"]
ATHLETE = "00000000-0000-4000-8000-0000000000c1"
UNCONFIRMED = "qualification:identity_identity_gate_kept_together_unconfirmed"

db = urlparse(DATABASE_URL)
if db.hostname not in ("127.0.0.1", "localhost") or not db.path.endswith("_test"):
    raise SystemExit("Refusing: DATABASE_URL must be a local database whose name ends in _test")
if urlparse(ENDPOINT).hostname not in ("127.0.0.1", "localhost"):
    raise SystemExit("Refusing: R2_ENDPOINT_URL must be local")

s3 = boto3.client("s3", endpoint_url=ENDPOINT, region_name="us-east-1", config=Config(s3={"addressing_style": "path"}))
s3.create_bucket(Bucket=BUCKET)
# The same browser access as the real bucket: without the exposed ETag, uploads in parts cannot finish.
s3.put_bucket_cors(Bucket=BUCKET, CORSConfiguration={"CORSRules": [{
    "AllowedOrigins": [os.environ["E2E_BASE_URL"]], "AllowedMethods": ["GET", "PUT", "HEAD"],
    "AllowedHeaders": ["*"], "ExposeHeaders": ["ETag"]}]})
if os.environ.get("E2E_FOOTAGE"):
    print("Real footage: the database and the bucket start empty")
    raise SystemExit(0)
with tempfile.TemporaryDirectory() as tmp:
    clip = Path(tmp) / "clip.mp4"
    # VP9: the test browser is Chromium without the licensed H.264 decoder.
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc=s=180x320:r=15:d=4",
                    "-c:v", "libvpx-vp9", "-b:v", "150k", "-pix_fmt", "yuv420p", str(clip)], check=True)
    video = clip.read_bytes()


def put(key: str) -> None:
    s3.put_object(Bucket=BUCKET, Key=key, Body=video, ContentType="video/mp4")


def draft(cur, name: str, *, publishable: bool, verdict: str, revision: str, issues=(), reasons=()) -> None:
    put(f"review/{name}")
    cur.execute(
        """INSERT INTO draft_publishability(storage_object_id, draft_name, part_index, publishable, qa_evidence_recorded,
             qa_verdict, qa_passed, manifest_revision, technical_issues, approval_blocked_reasons)
           VALUES (%s, %s, 1, %s, true, %s, %s, %s, %s, %s)""",
        (f"review/{name}", name, publishable, verdict, publishable, revision, json.dumps(list(issues)), json.dumps(list(reasons))))


with psycopg.connect(DATABASE_URL, autocommit=True) as conn, conn.cursor() as cur:
    cur.execute("INSERT INTO athletes(id, label) VALUES (%s, 'surfer in a blue rash guard')", (ATHLETE,))
    for i in range(1, 8):
        preview, full = f"reels/2026-12-20/{i}_preview.mp4", f"reels/2026-12-20/{i}_full.mp4"
        put(preview)
        put(full)
        cur.execute(
            """INSERT INTO reels(token, status, expires_at, athlete_id, sport, recording_date, storage_path, full_storage_path,
                 preview_duration_sec, full_duration_sec, athlete_desc)
               VALUES (%s, %s, now() + interval '3 days', %s, 'surfing', '2026-12-20', %s, %s, 10, 24, 'surfer in a blue rash guard')""",
            (f"demo-reel-{i:04d}", "sold" if i == 7 else "published", ATHLETE, preview, full))
    # Somebody is paying for clip 6 right now. Cleaning must keep its files, and those of the sold clip 7.
    cur.execute("INSERT INTO purchases(reel_id, token, amount_ils) SELECT id, token, 4900 FROM reels WHERE token = 'demo-reel-0006'")
    draft(cur, "surf_maya_part1.mp4", publishable=True, verdict="PASS", revision="r1")
    put(f"previews/review/{len(video)}_surf_maya_part1.mp4")
    put("previews/review/1_surf_dan_part1.mp4")  # of an older version of that draft
    draft(cur, "surf_two_videos_part1.mp4", publishable=False, verdict="PASS", revision="r2",
          issues=[UNCONFIRMED, "qa_gate_review_required"],
          reasons=["qa_gate:IDENTITY_UNCONFIRMED: the same athlete across these sources was not independently confirmed (x)",
                   f"{UNCONFIRMED}:a.mp4"])
    lost = "qualification:lead_before_verified_actor:ev2_1"
    draft(cur, "surf_lost_track_part1.mp4", publishable=False, verdict="PASS", revision="r4",
          issues=[lost], reasons=[f"{lost}:b.mp4"])
    draft(cur, "surf_dan_part1.mp4", publishable=False, verdict="FAIL", revision="r3",
          issues=["actor continuity below threshold"], reasons=["Athlete leaves the frame for 2.1s"])
    cur.execute("INSERT INTO support_tickets(message, status) VALUES ('I paid but cannot find the download button', 'open')")
print("Seeded")
