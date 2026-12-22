#!/usr/bin/env python3
"""Isolated qualification run helper (see integrations/qualification.py).

  seed      --run-id ID --batch B   verified server-side COPY of the batch's verified source_uploads objects into
                                    qualification/<ID>/<same key>
                                    (production read-only; same bytes, ETag and size checked; never overwrites)
  seed-database --batch B           describe the batch's objects in R2 as verified uploads in the run's own temporary
                                    database (DATABASE_URL, name must end in _test). The production database is not used
  snapshot  --out FILE              read-only fingerprint of production state: R2 review/, approved/,
                                    pending_payment/, previews/, metadata/source_state/, raw/ and of the tables the Review
                                    screen and Discover read, in the database that the run is connected to
  compare   A B                     fail (exit 1) when two snapshots differ anywhere
  seed-check --run-id ID --batch B  every seeded object byte-identical (size + ETag) to its production source
  cleanup   --run-id ID             delete objects under qualification/<ID>/ ONLY (refuses any other key)
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import urllib.parse
import urllib.request
from pathlib import Path

try:
    from botocore.exceptions import ClientError
except ImportError:   # local tooling without boto3: seed/check are CI-only
    class ClientError(Exception):
        pass

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

PROD_PREFIXES = ("raw/", "review/", "approved/", "pending_payment/", "previews/", "metadata/source_state/")
REVIEW_TABLES = ("drafts", "draft_publishability", "reels", "reprocess_requests", "pipeline_status")
_RUN_ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{3,62}$")


def _raw_client():
    """Plain boto3 client (NOT the namespaced one): used only for read-only listing and namespace writes here."""
    os.environ.pop("SPORTREEL_QUALIFICATION_RUN_ID", None)
    from integrations import r2_storage
    return r2_storage._client(), r2_storage._bucket()


def _list(client, bucket, prefix):
    out = []
    for page in client.get_paginator("list_objects_v2").paginate(Bucket=bucket, Prefix=prefix):
        out += page.get("Contents", [])
    return out


def _ns(run_id: str) -> str:
    if not _RUN_ID_RE.match(run_id):
        raise SystemExit(f"invalid run id {run_id!r}")
    return f"qualification/{run_id}/"


def _original(client, bucket, key: str) -> str:
    """Where a raw/ original is now: a finished production run has moved it to processed/."""
    try:
        client.head_object(Bucket=bucket, Key=key)
        return key
    except ClientError as exc:
        if not key.startswith("raw/") or exc.response.get("Error", {}).get("Code") not in ("404", "NoSuchKey", "NotFound"):
            raise
        return "processed/" + key[len("raw/"):]


def batch_source_keys(batch: str) -> list[str]:
    """The batch's admitted inputs, as production recorded them: verified, not removed/superseded source_uploads."""
    base = os.environ["DB_REST_URL"].rstrip("/")
    key = os.environ["DB_REST_KEY"]
    q = urllib.parse.urlencode({"batch_id": f"eq.{batch}", "status": "eq.verified", "removed_at": "is.null",
                                "superseded_at": "is.null", "select": "storage_key,content_sha256"})
    req = urllib.request.Request(f"{base}/rest/v1/source_uploads?{q}", headers={"apikey": key, "Authorization": f"Bearer {key}"})
    rows = json.loads(urllib.request.urlopen(req, timeout=30).read())
    keys = sorted({r["storage_key"] for r in rows if r.get("storage_key")})
    if not keys:
        raise SystemExit(f"batch {batch} has no verified source_uploads")
    return keys


def seed_database(batch: str) -> int:
    """Rows for the batch's originals as they are in R2, hashed from their bytes."""
    from concurrent.futures import ThreadPoolExecutor

    import psycopg

    url = os.environ["DATABASE_URL"]
    if not urllib.parse.urlsplit(url).path.endswith("_test"):
        raise SystemExit("refusing: seed-database writes only to a database whose name ends in _test")
    client, bucket = _raw_client()
    objects = {}
    # A finished production run moves its inputs from raw/ to processed/.
    for prefix in (f"raw/{batch}/", f"processed/{batch}/"):
        for o in _list(client, bucket, prefix):
            if o["Key"].lower().endswith((".mp4", ".mov")):
                objects.setdefault(os.path.basename(o["Key"]), o)
    if not objects:
        raise SystemExit(f"batch {batch} has no videos in R2")

    def digest(o: dict) -> str:
        h = hashlib.sha256()
        for chunk in client.get_object(Bucket=bucket, Key=o["Key"])["Body"].iter_chunks(1 << 20):
            h.update(chunk)
        return h.hexdigest()

    names = sorted(objects)
    with ThreadPoolExecutor(4) as pool:
        digests = list(pool.map(lambda name: digest(objects[name]), names))
    with psycopg.connect(url) as conn:
        conn.execute("INSERT INTO upload_batches(batch_id, state, expected_file_count) VALUES (%s, 'collecting', %s)",
                     (batch, len(names)))
        for name, sha in zip(names, digests):
            size = objects[name]["Size"]
            conn.execute(
                "INSERT INTO source_uploads(batch_id, storage_key, source_filename, mime_type, status, source_size_bytes,"
                " verified_size_bytes, verified_at, content_sha256) VALUES (%s, %s, %s, 'video/mp4', 'verified', %s, %s, now(), %s)",
                (batch, f"raw/{batch}/{name}", name, size, size, sha))
    print(json.dumps({"batch": batch, "videos": len(names), "bytes": sum(o["Size"] for o in objects.values()),
                      "different_contents": len(set(digests))}))
    return 0


def seed(run_id: str, batch: str) -> int:
    client, bucket = _raw_client()
    ns = _ns(run_id)
    keys = batch_source_keys(batch)
    copied = present = 0
    for src_key in keys:
        original = _original(client, bucket, src_key)
        o = client.head_object(Bucket=bucket, Key=original)
        dest = ns + src_key
        assert dest.startswith(ns), dest
        try:
            head = client.head_object(Bucket=bucket, Key=dest)
            if head["ContentLength"] != o["ContentLength"] or head.get("ETag") != o.get("ETag"):
                raise SystemExit(f"namespace object differs from source, refusing to overwrite: {dest}")
            present += 1
            continue
        except ClientError as exc:
            if exc.response.get("Error", {}).get("Code") not in ("404", "NoSuchKey", "NotFound"):
                raise
        client.copy_object(Bucket=bucket, Key=dest, CopySource={"Bucket": bucket, "Key": original})
        head = client.head_object(Bucket=bucket, Key=dest)
        if head["ContentLength"] != o["ContentLength"] or head.get("ETag") != o.get("ETag"):
            raise SystemExit(f"copy verification failed: {src_key} -> {dest}")
        copied += 1
    print(json.dumps({"namespace": ns, "batch": batch, "objects": len(keys), "copied": copied, "already_present": present}))
    return 0


def seed_check(run_id: str, batch: str) -> int:
    client, bucket = _raw_client()
    ns = _ns(run_id)
    bad, n = [], 0
    for key in batch_source_keys(batch):
        n += 1
        a = client.head_object(Bucket=bucket, Key=_original(client, bucket, key))
        try:
            b = client.head_object(Bucket=bucket, Key=ns + key)
        except ClientError:
            bad.append(key); continue
        if a["ContentLength"] != b["ContentLength"] or a.get("ETag") != b.get("ETag"):
            bad.append(key)
    extra = [o["Key"] for o in _list(client, bucket, ns + "raw/") if o["Key"][len(ns):] not in set(batch_source_keys(batch))]
    print(json.dumps({"sources": n, "mismatched_or_missing": bad[:10], "unexpected_in_namespace_raw": extra[:10]}))
    return 1 if bad or extra or not n else 0


def _db_rows(table: str) -> tuple[int, str]:
    base = os.environ["DB_REST_URL"].rstrip("/")
    key = os.environ["DB_REST_KEY"]
    rows, offset = [], 0
    while True:
        req = urllib.request.Request(f"{base}/rest/v1/{table}?select=*", headers={
            "apikey": key, "Authorization": f"Bearer {key}", "Range-Unit": "items", "Range": f"{offset}-{offset + 999}"})
        batch = json.loads(urllib.request.urlopen(req, timeout=60).read())
        rows += batch
        if len(batch) < 1000:
            break
        offset += 1000
    canon = json.dumps(sorted(rows, key=lambda r: json.dumps(r, sort_keys=True, default=str)), sort_keys=True, default=str)
    return len(rows), hashlib.sha256(canon.encode()).hexdigest()


def snapshot(out: Path) -> int:
    client, bucket = _raw_client()
    snap = {"r2": {}, "database": {}}
    for prefix in PROD_PREFIXES:
        objs = sorted((o["Key"], o["Size"], o.get("ETag")) for o in _list(client, bucket, prefix))
        snap["r2"][prefix] = {"objects": len(objs), "sha256": hashlib.sha256(json.dumps(objs).encode()).hexdigest()}
    for table in REVIEW_TABLES:
        try:
            n, digest = _db_rows(table)
            snap["database"][table] = {"rows": n, "sha256": digest}
        except Exception as exc:          # a table that cannot be read is reported, never assumed unchanged
            snap["database"][table] = {"error": f"{type(exc).__name__}: {str(exc)[:120]}"}
    out.write_text(json.dumps(snap, indent=1, sort_keys=True))
    print(json.dumps(snap, sort_keys=True))
    return 0


def compare(a: Path, b: Path) -> int:
    sa, sb = json.loads(a.read_text()), json.loads(b.read_text())
    diffs = []
    for area in ("r2", "database"):
        for k in sorted(set(sa[area]) | set(sb[area])):
            if sa[area].get(k) != sb[area].get(k) or "error" in (sa[area].get(k) or {}):
                diffs.append({"area": area, "item": k, "before": sa[area].get(k), "after": sb[area].get(k)})
    print(json.dumps({"identical": not diffs, "differences": diffs}, indent=1))
    return 1 if diffs else 0


def cleanup(run_id: str) -> int:
    client, bucket = _raw_client()
    ns = _ns(run_id)
    from integrations import r2_storage
    objs = _list(client, bucket, ns)
    for o in objs:
        if not o["Key"].startswith(ns):
            raise SystemExit(f"refusing to delete {o['Key']!r} outside {ns}")
        r2_storage.delete_object(o["Key"])   # guarded: an original source key (raw/, processed/ video) is refused
    print(json.dumps({"deleted": len(objs), "namespace": ns}))
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("seed"); s.add_argument("--run-id", required=True); s.add_argument("--batch", required=True)
    s = sub.add_parser("seed-check"); s.add_argument("--run-id", required=True); s.add_argument("--batch", required=True)
    s = sub.add_parser("seed-database"); s.add_argument("--batch", required=True)
    s = sub.add_parser("snapshot"); s.add_argument("--out", required=True, type=Path)
    s = sub.add_parser("compare"); s.add_argument("a", type=Path); s.add_argument("b", type=Path)
    s = sub.add_parser("cleanup"); s.add_argument("--run-id", required=True)
    a = ap.parse_args()
    if a.cmd == "seed":
        return seed(a.run_id, a.batch)
    if a.cmd == "seed-check":
        return seed_check(a.run_id, a.batch)
    if a.cmd == "seed-database":
        return seed_database(a.batch)
    if a.cmd == "snapshot":
        return snapshot(a.out)
    if a.cmd == "compare":
        return compare(a.a, a.b)
    return cleanup(a.run_id)


if __name__ == "__main__":
    raise SystemExit(main())
