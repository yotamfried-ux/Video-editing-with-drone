#!/usr/bin/env python3
"""Put the videos of a site run (site_run_config.json) in an empty folder: the archive from R2, or public videos.

Reads only. Usage: get_footage.py CONFIG FOLDER
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path


def archive(rule: dict, folder: Path) -> None:
    import boto3

    endpoint = os.getenv("R2_ENDPOINT_URL") or f"https://{os.environ['R2_ACCOUNT_ID']}.r2.cloudflarestorage.com"
    s3 = boto3.client("s3", endpoint_url=endpoint, region_name="auto", aws_access_key_id=os.environ["R2_ACCESS_KEY_ID"],
                      aws_secret_access_key=os.environ["R2_SECRET_ACCESS_KEY"])
    bucket = os.environ["R2_BUCKET"]
    pages = s3.get_paginator("list_objects_v2").paginate(Bucket=bucket, Prefix="raw/")
    keys = [o["Key"] for page in pages for o in page.get("Contents", []) if re.fullmatch(rule["key_pattern"], o["Key"])]
    if len(keys) != rule["expected"]:
        raise SystemExit(f"{len(keys)} originals match, not {rule['expected']}")
    with ThreadPoolExecutor(4) as pool:
        # The camera's own file name, as the operator has it on disk.
        list(pool.map(lambda key: s3.download_file(bucket, key, str(folder / re.sub(r"^.*?(DJI_)", r"\1", key))), keys))


def patient_open(request: urllib.request.Request):
    """A host that says "too many requests" gets the pause it asks for."""
    for _ in range(4):
        try:
            return urllib.request.urlopen(request, timeout=300)
        except urllib.error.HTTPError as error:
            if error.code != 429:
                raise
            wait = error.headers.get("Retry-After") or ""
            time.sleep(min(int(wait) if wait.isdigit() else 60, 600))
    return urllib.request.urlopen(request, timeout=300)


def public(rule: dict, folder: Path) -> None:
    """Cut pieces of openly licensed videos."""
    for i, piece in enumerate(rule["clips"], 1):
        source = folder.parent / f"source-{abs(hash(piece['url']))}"
        if not source.exists():
            request = urllib.request.Request(urllib.parse.quote(piece["url"], safe=":/%?=&"), headers={"User-Agent": "GenericTestClient/1.0"})
            with patient_open(request) as answer, open(source, "wb") as out:
                while block := answer.read(1 << 20):
                    out.write(block)
        start, end = piece["cut_sec"]
        subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-ss", str(start), "-t", str(end - start), "-i", str(source), "-an",
                        "-c:v", "libx264", "-crf", "16", "-pix_fmt", "yuv420p", str(folder / f"clip_{i:02d}.mp4")], check=True)


def main() -> int:
    config, folder = json.loads(Path(sys.argv[1]).read_text()), Path(sys.argv[2])
    folder.mkdir(parents=True)
    {"archive": archive, "public": public}[config["footage"]["kind"]](config["footage"], folder)
    sizes = [f.stat().st_size for f in folder.iterdir()]
    print(f"{len(sizes)} videos, {sum(sizes) / 1e6:.0f} MB")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
