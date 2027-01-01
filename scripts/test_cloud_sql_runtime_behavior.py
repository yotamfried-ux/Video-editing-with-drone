#!/usr/bin/env python3
"""Behaviour of the pipeline's Cloud SQL access and Cloud Run entrypoint against a real PostgreSQL.

    PGHOST=127.0.0.1 PGUSER=postgres web-api/scripts/prepare-test-db.sh sportreel_pipeline_test
    TEST_DATABASE_URL=postgresql://postgres@127.0.0.1:5432/sportreel_pipeline_test \\
        python scripts/test_cloud_sql_runtime_behavior.py

The database must be local and disposable (name ending in _test); the test deletes the rows it uses.
"""
from __future__ import annotations

import base64
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "scripts")]

DSN = os.getenv("TEST_DATABASE_URL", "")
if not DSN:
    print("SKIPPED: TEST_DATABASE_URL is not set")
    raise SystemExit(0)
_url = urllib.parse.urlparse(DSN)
if _url.hostname not in ("127.0.0.1", "localhost") or not _url.path.endswith("_test"):
    raise SystemExit("Refusing: TEST_DATABASE_URL must be a local database whose name ends in _test")
for _name in ("CLOUD_SQL_DATABASE_URL", "DATABASE_URL"):
    os.environ[_name] = DSN + "?connection_limit=5&pool_timeout=20"  # as stored for the web API (Prisma style)
for _name in ("R2_ACCOUNT_ID", "R2_BUCKET", "STORAGE_BACKEND", "RESET", "FULL_CLEAN", "TRACKED_RUN_ID"):
    os.environ.pop(_name, None)

import cloud_run_pipeline_entrypoint as entry  # noqa: E402
from integrations import run_status, reel_store as store  # noqa: E402
from integrations.pg_client import PgClient  # noqa: E402

entry.configure()
REST = os.environ["DB_REST_URL"]
db = PgClient()


def rest(method: str, path: str, body=None, prefer: str = ""):
    request = urllib.request.Request(f"{REST}/rest/v1/{path}", method=method,
                                     data=None if body is None else json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json", "Prefer": prefer})
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            return response.status, json.loads(response.read())
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read())


def raises(fn, text: str) -> None:
    try:
        fn()
    except Exception as exc:  # noqa: BLE001
        assert text in str(exc), exc
    else:
        raise AssertionError(f"expected an error containing {text!r}")


def new_run(**fields) -> str:
    row = {"source": "manual", "status": "queued", "stage": "dispatching", "meta": {}, "input_files": [], **fields}
    return db.table("pipeline_runs").insert(row).execute().data[0]["id"]


def run_row(run_id: str) -> dict:
    return db.table("pipeline_runs").select("*").eq("id", run_id).single().execute().data


def test_rows_are_json_ready_and_json_columns_round_trip() -> None:
    run_id = new_run(meta={"mode": "simple_raw", "nested": [1, "ב"]}, input_files=[{"key": "raw/a.mp4"}])
    row = run_row(run_id)
    json.dumps(row)
    assert isinstance(row["id"], str) and isinstance(row["queued_at"], str)
    assert row["meta"]["nested"] == [1, "ב"] and row["input_files"] == [{"key": "raw/a.mp4"}]


def test_upserts_use_the_real_primary_key() -> None:
    name = f"draft_{uuid.uuid4().hex}.mp4"
    for sport in ("surf", "kite"):
        store.record_draft(name, [{"id": "raw/a.mp4", "name": "a.mp4"}], sport, "red board", athlete_key="A1")
    assert store.lookup_draft_record(name)["sport"] == "kite"
    assert store.lookup_draft_sources(name) == [{"id": "raw/a.mp4", "name": "a.mp4"}]
    record = {"storage_object_id": f"review/{name}", "draft_name": name, "part_index": 1, "manifest_revision": "r1",
              "publishable": True, "qa_evidence_recorded": True, "qa_verdict": "PASS", "qa_passed": True,
              "technical_issues": [], "approval_blocked_reasons": ["x"]}
    store.upsert_draft_publishability(record)
    store.revoke_draft_publishability(record["storage_object_id"], "replaced")
    row = db.table("draft_publishability").select("*").eq("draft_name", name).single().execute().data
    assert row["publishable"] is False and row["approval_blocked_reasons"] == ["replaced"]


def test_dropped_or_unknown_filters_never_widen_a_write() -> None:
    raises(lambda: db.table("reels").delete().execute(), "every row")
    raises(lambda: db.table("reels").update({"sport": "x"}).execute(), "every row")
    raises(lambda: db.table("reels").select("id, athletes(label)").execute(), "Embedded")
    status, body = rest("PATCH", "pipeline_runs?id=fts.abc", {"status": "failed"})
    assert status == 400 and "unsupported filter" in body["message"]


def test_a_finished_run_is_not_overwritten_as_failed() -> None:
    done, dead = new_run(status="succeeded"), new_run(status="running")
    for run_id in (done, dead):
        entry.script("finalize_unfinished_run.py", "--table", "pipeline_runs", "--run-id", run_id)
    assert run_row(done)["status"] == "succeeded"
    assert run_row(dead)["status"] == "failed"


def test_rest_lists_upserts_and_functions() -> None:
    a, b = new_run(), new_run()
    _, rows = rest("GET", f'pipeline_runs?id=in.("{a}",{b})&select=id&order=id.desc&limit=5')
    assert [row["id"] for row in rows] == sorted([a, b], reverse=True)
    _, rows = rest("POST", "pipeline_status?on_conflict=id", {"id": 1, "stage": "qa", "progress": 0.5, "meta": {"n": 1}},
                   "resolution=merge-duplicates")
    assert rows[0]["stage"] == "qa" and rows[0]["meta"] == {"n": 1}
    status, body = rest("POST", "rpc/assert_upload_batch_ready", {"p_batch_id": "missing"})
    assert status == 400 and "upload batch missing not found" in body["message"], body


def test_run_status_keeps_dispatch_metadata() -> None:
    os.environ["PIPELINE_RUN_ID"] = run_id = new_run(meta={"batch_id": "b1"})
    try:
        run_status.mark_run_strict(status="running", stage="qa", progress=0.4, meta={"drafts": 2})
        run_status.mark_terminal_run_strict(status="succeeded", stage="finished", progress=1.0)
        state = run_status.read_terminal_state()
    finally:
        del os.environ["PIPELINE_RUN_ID"]
    assert state["run"]["status"] == "succeeded" and state["global"]["stage"] == "done"
    assert state["run"]["meta"]["batch_id"] == "b1" and state["run"]["meta"]["drafts"] == 2


def test_reprocess_claim_and_close() -> None:
    draft, run_id = f"d_{uuid.uuid4().hex}.mp4", new_run()
    store.upsert_qa_reedit_task(draft, {"qa_review_required": True, "defects": [{"type": "CUT", "note": "early"}]})
    task = db.table("reprocess_requests").select("*").eq("draft_name", draft).single().execute().data
    assert task["status"] == "qa_blocked" and task["approval_blocked_reasons"] == ["CUT: early"]
    db.table("reprocess_requests").update({"status": "pending"}).eq("id", task["id"]).execute()
    assert store.claim_reprocess(task["id"], run_id) and not store.claim_reprocess(task["id"], run_id)
    verdict = {"verified": True, "repair_output_sha256": "abc"}
    assert store.close_reprocess_requests({task["id"]: verdict}, run_id) == {task["id"]: "done"}


def test_published_reel_is_stored_in_r2_under_the_key_the_web_signs(tmp: Path) -> None:
    from integrations import r2_storage
    uploads, original = [], r2_storage.upload_object
    r2_storage.upload_object = lambda path, key, content_type=None: uploads.append(key)
    video = tmp / "reel.mp4"
    video.write_bytes(b"x")
    try:
        ids = [store.publish_reel_approved(str(video), "surf_2026-12-01.mp4", "approved/surf_2026-12-01.mp4",
                                           {"sport": "surf", "description": "red board"}, full_path=str(video),
                                           preview_duration=8, full_duration=24, athlete_key="A7") for _ in range(2)]
    finally:
        r2_storage.upload_object = original
    rows = db.table("reels").select("*").in_("id", ids).execute().data
    assert sorted(uploads) == sorted(k for row in rows for k in (row["storage_path"], row["full_storage_path"]))
    assert all(key.startswith("reels/2026-12-01/") for key in uploads)
    assert rows[0]["athlete_id"] and rows[0]["athlete_id"] == rows[1]["athlete_id"], "one athlete per athlete key"


def _entrypoint(run_id: str, *, env: dict | None = None, pipeline=None) -> tuple[int, list[str], dict]:
    """Run main() with the heavy steps recorded instead of executed; the database steps are real."""
    steps, seen, real = [], {}, entry.run_cmd
    real_steps = ("finalize_", "check_qa_reedit_schema")

    def fake(cmd, check=True):
        name = Path(cmd[1]).name + "".join(f" {arg}" for arg in cmd[2:] if arg.startswith("--") and arg != "--run-id")
        steps.append(name)
        if any(token in cmd[1] for token in real_steps):
            return real(cmd, check)
        if "run_pipeline_with_diagnostics" in cmd[1]:
            seen.update(os.environ)
            return pipeline() if pipeline else 0
        return 0

    saved = dict(os.environ)
    os.environ.update({"PIPELINE_MODE": "run", "TRACKED_RUN_ID": run_id, **(env or {})})
    entry.run_cmd = fake
    try:
        code = entry.main()
    except SystemExit as exc:
        code = exc.code
    finally:
        entry.run_cmd = real
        os.environ.clear()
        os.environ.update(saved)
    return code, steps, seen


def _batch_run() -> tuple[str, str]:
    batch, manifest = f"batch_{uuid.uuid4().hex[:8]}", [{"storage_key": "raw/a.mp4"}]
    run_id = new_run(meta={"batch_id": batch}, input_files=manifest)
    db.table("upload_batches").insert({"batch_id": batch, "expected_file_count": 1, "state": "running",
                                       "pipeline_run_id": run_id, "input_manifest": manifest}).execute()
    return run_id, batch


def _batch_state(batch: str) -> str:
    return db.table("upload_batches").select("state").eq("batch_id", batch).single().execute().data["state"]


def test_entrypoint_runs_without_a_batch() -> None:
    def pipeline():
        run_status.mark_terminal_run_strict(status="succeeded", stage="finished", progress=1.0)
        return 0

    run_id = new_run()
    code, steps, seen = _entrypoint(run_id, pipeline=pipeline)
    assert code == 0 and run_row(run_id)["status"] == "succeeded"
    assert seen["PIPELINE_RUN_ID"] == run_id and seen["QA_GATE"] == "false"
    assert not any("reset_and_rerun" in step for step in steps)


def test_entrypoint_passes_the_frozen_batch_and_resets_on_request() -> None:
    run_id, batch = _batch_run()

    def pipeline():
        run_status.mark_terminal_run_strict(status="succeeded", stage="finished", progress=1.0)
        return 0

    code, steps, seen = _entrypoint(run_id, env={"RESET": "true", "FULL_CLEAN": "true"}, pipeline=pipeline)
    assert code == 0 and seen["RAW_BATCH_ID"] == batch
    assert json.loads(base64.b64decode(seen["SPORTREEL_INPUT_MANIFEST_B64"])) == [{"storage_key": "raw/a.mp4"}]
    reset = steps.index("reset_and_rerun.py --reset-only --full-clean")
    assert reset < steps.index("preflight_frozen_inputs.py --phase") < steps.index("run_pipeline_with_diagnostics.sh")
    assert _batch_state(batch) == "completed"


def test_entrypoint_never_leaves_a_run_active() -> None:
    run_id, batch = _batch_run()
    code, _, _ = _entrypoint(run_id, pipeline=lambda: 1)
    assert code == 1 and run_row(run_id)["status"] == "failed" and _batch_state(batch) == "failed"

    def killed():
        entry._on_sigterm(15, None)

    run_id, batch = _batch_run()
    code, _, _ = _entrypoint(run_id, pipeline=killed)
    assert code == 143 and _batch_state(batch) == "failed"
    assert "cancelled or timed out" in run_row(run_id)["error"]


def test_entrypoint_refuses_automatic_retries() -> None:
    run_id = new_run()
    code, steps, _ = _entrypoint(run_id, env={"CLOUD_RUN_TASK_ATTEMPT": "1"})
    assert code == 1 and run_row(run_id)["status"] == "failed"
    assert not any("run_pipeline" in step for step in steps)


def test_entrypoint_cleans_invisible_characters_around_settings() -> None:
    saved = dict(os.environ)
    try:
        os.environ.update({"GEMINI_API_KEY": "\ufeffkey-1\r\n", "R2_BUCKET": "two words"})
        entry.clean_settings()
        assert (os.environ["GEMINI_API_KEY"], os.environ["R2_BUCKET"]) == ("key-1", "two words")
    finally:
        os.environ.clear()
        os.environ.update(saved)


def test_entrypoint_checks_the_model_before_the_analysis() -> None:
    _, steps, _ = _entrypoint(new_run(), pipeline=lambda: 1)
    assert steps.index("check_gemini_access.py") < steps.index("run_pipeline_with_diagnostics.sh")


def main() -> int:
    import tempfile
    tests = [(name, fn) for name, fn in globals().items() if name.startswith("test_")]
    for name, fn in tests:
        with tempfile.TemporaryDirectory() as tmp:
            fn(*([Path(tmp)] if fn.__code__.co_argcount else []))
        print(f"ok {name}")
    print(f"{len(tests)} Cloud SQL runtime checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
