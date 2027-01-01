#!/usr/bin/env python3
"""A run on videos uploaded from the app reaches the pipeline with exactly those videos.

Real database functions, real R2 code against a local S3 server (moto), the real Cloud Run entrypoint with its real
preflight, and the pipeline's real admission of sources. Only the analysis itself and the weights check are left out.

    TEST_DATABASE_URL=postgresql://postgres@127.0.0.1:5432/sportreel_pipeline_test python scripts/test_app_upload_batch_run.py
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "scripts")]
PORT = 5598
BUCKET = "app-upload-batch"
ADMIT = """
import json, sys
import pipeline.r2_batch_scope as scope
import integrations.r2_storage as r2
scope.install()
videos = r2.get_new_videos()
for video in videos:
    assert open(r2.download_video(video["id"], video["name"]), "rb").read()
    r2.mark_as_processed(video["id"])
json.dump(sorted(video["id"] for video in videos), open(sys.argv[1], "w"))
"""

os.environ.update({
    "STORAGE_BACKEND": "r2", "R2_ACCOUNT_ID": "test", "R2_BUCKET": BUCKET, "R2_ENDPOINT_URL": f"http://127.0.0.1:{PORT}",
    "R2_ACCESS_KEY_ID": "test", "R2_SECRET_ACCESS_KEY": "test", "AWS_DEFAULT_REGION": "us-east-1", "R2_MAX_ATTEMPTS": "1",
})
_storage = {name: os.environ[name] for name in ("STORAGE_BACKEND", "R2_ACCOUNT_ID", "R2_BUCKET")}
from test_cloud_sql_runtime_behavior import db, entry, run_row  # noqa: E402  (skips without TEST_DATABASE_URL)

os.environ.update(_storage)  # that module clears them for its own checks


def upload(s3, batch: str, files: dict[str, bytes], folder: str = "") -> list[str]:
    """What the app's upload does: register the batch, store each file, verify its size."""
    keys = [f"raw/{folder}{batch}_{name}" for name in files]
    db.rpc("register_upload_batch", {"p_batch_id": batch, "p_additional_file_count": len(files),
                                     "p_source_kind": "operator", "p_grouping_kind": "unassigned"}).execute()
    for key, (name, body) in zip(keys, files.items()):
        s3.put_object(Bucket=BUCKET, Key=key, Body=body)
        db.table("source_uploads").insert({
            "batch_id": batch, "storage_key": key, "source_filename": name, "status": "verified",
            "source_size_bytes": len(body), "verified_size_bytes": len(body),
            "verified_at": entry_now()}).execute()
    db.rpc("refresh_upload_batch_state", {"p_batch_id": batch}).execute()
    return sorted(keys)


def entry_now() -> str:
    from datetime import datetime, timezone
    return datetime.now(timezone.utc).isoformat()


def start(batch: str) -> str:
    manifest = db.table("upload_batches").select("state,input_manifest").eq("batch_id", batch).single().execute().data
    assert manifest["state"] == "ready", manifest
    run_id = db.table("pipeline_runs").insert({
        "source": "manual", "status": "queued", "stage": "dispatching", "meta": {"batch_id": batch},
        "input_files": manifest["input_manifest"]}).execute().data[0]["id"]
    db.rpc("mark_upload_batch_running", {"p_batch_id": batch, "p_pipeline_run_id": run_id}).execute()
    return run_id


def run(run_id: str) -> tuple[int, list[str] | None]:
    """The entrypoint as Cloud Run starts it; (exit code, the videos the pipeline admitted or None)."""
    real = entry.run_cmd
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "admitted.json"

        def without_analysis(cmd, check=True):
            if "run_pipeline_with_diagnostics" in cmd[1]:
                return subprocess.run([sys.executable, "-c", ADMIT, str(out)], cwd=ROOT).returncode
            if any(name in cmd[1] for name in ("preflight_yolo_weights", "check_gemini_access", "assert_cold_inference", "verify_qa_reedit",
                                               "print_run_diagnostics")):
                return 0
            return real(cmd, check)

        saved = dict(os.environ)
        os.environ.update({"PIPELINE_MODE": "run", "TRACKED_RUN_ID": run_id, "TMP_DIR": tmp,
                           "PROCESSED_IDS_FILE": str(Path(tmp) / "processed.json")})
        entry.run_cmd = without_analysis
        try:
            code = entry.main()
        except SystemExit as exc:
            code = exc.code
        finally:
            entry.run_cmd = real
            os.environ.clear()
            os.environ.update(saved)
        return code, json.loads(out.read_text()) if out.exists() else None


def main() -> int:
    import logging
    import uuid

    import boto3
    from moto.server import ThreadedMotoServer
    logging.getLogger("werkzeug").setLevel(logging.ERROR)
    server = ThreadedMotoServer(port=PORT, verbose=False)
    server.start()
    try:
        s3 = boto3.client("s3", endpoint_url=os.environ["R2_ENDPOINT_URL"], aws_access_key_id="test",
                          aws_secret_access_key="test", region_name="us-east-1")
        s3.create_bucket(Bucket=BUCKET)
        tag = uuid.uuid4().hex[:8]
        a, b, c = (f"{name}-{tag}-".encode() * 500 for name in "abc")

        waiting = upload(s3, f"batch_old_{tag}", {"a.MP4": a, "c.MP4": c})
        wanted = upload(s3, f"batch_new_{tag}", {"a.MP4": a, "b.MP4": b})  # a.MP4 was already uploaded before
        code, admitted = run(start(f"batch_new_{tag}"))
        assert (code, admitted) == (0, wanted), (code, admitted)
        print("ok a run on an upload from the app admits exactly its videos, a repeated one included")

        stored = {item["Key"] for item in s3.list_objects_v2(Bucket=BUCKET, Prefix="raw/")["Contents"]}
        assert stored == {*waiting, *wanted}
        print("ok every original stays in raw/")

        legacy = f"batch_folder_{tag}"
        wanted = upload(s3, legacy, {"d.MP4": b"d" + c}, folder=f"{legacy}/")
        assert run(start(legacy)) == (0, wanted)
        print("ok a batch in its own folder (uploads before 2026-10-20) still runs")

        broken = f"batch_missing_{tag}"
        keys = upload(s3, broken, {"e.MP4": b"e" + c})
        s3.delete_object(Bucket=BUCKET, Key=keys[0])
        run_id = start(broken)
        code, admitted = run(run_id)
        row = run_row(run_id)
        assert code != 0 and admitted is None and row["status"] == "failed", (code, admitted, row)
        assert "preflight_frozen_inputs.py" in row["error"], row["error"]
        s3.put_object(Bucket=BUCKET, Key=keys[0], Body=b"e" + c)
        for _ in range(2):  # the admission alone leaves the run unfinished, so it ends as failed
            db.table("pipeline_runs").update({"status": "queued", "finished_at": None}).eq("id", run_id).execute()
            assert run(run_id) == (0, keys)
            batch = db.table("upload_batches").select("state,input_manifest").eq("batch_id", broken).single().execute().data
            assert (batch["state"], len(batch["input_manifest"])) == ("failed", 1), batch
        print("ok a failed run can be repeated, more than once")
        print("ok a missing video stops the run before analysis, and the error names the step")
    finally:
        server.stop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
