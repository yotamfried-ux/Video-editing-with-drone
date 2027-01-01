#!/usr/bin/env python3
"""Cloud Run Job entrypoint for the SportReel pipeline.

PIPELINE_MODE:
  run      (default) process footage for one tracked run (TRACKED_RUN_ID), optionally after a reset
  deliver  publish one approved reel (DELIVERY_RUN_ID, DELIVERY_APPROVED_FILE_ID, DELIVERY_APPROVED_FILE_NAME)
  qualify  cold run with diagnostics, inputs from the environment
  smoke    check imports, weights, database and storage without processing anything

The steps are those of .github/workflows/pipeline-run.yml and deliver.yml. Whatever happens (a failed preflight,
a crash, Cloud Run stopping the task), the run row and its upload batch end in a final state, so the operator is
never left with a run that looks active and blocks the next one.
"""
from __future__ import annotations

import os
import signal
import subprocess
import sys
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlparse, urlunparse

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

PRISMA_ONLY_PARAMS = {"connection_limit", "pool_timeout", "schema", "pgbouncer"}

# Same values as the "Run pipeline" step of pipeline-run.yml. The job configuration can override each one.
RUN_DEFAULTS = {
    "SPORTREEL_STRICT_COLD_INFERENCE": "1",
    "LLM_CACHE": "0",
    "LLM_CACHE_DIR": "/tmp/llm-cache",
    "SPORTREEL_IDENTITY_REVIEW_DECISIONS": "",
    "ANALYSIS_WORKERS": "3",
    "SPORTREEL_REQUIRE_PERCEPTION": "1",
    "SPORTREEL_REQUIRE_EXPLICIT_SCOPE": "1",
    "SPORTREEL_ULTRALYTICS_MODEL": "yolo11s.pt",
    "SPORTREEL_ULTRALYTICS_TRACKER": "botsort.yaml",
    "SPORTREEL_ULTRALYTICS_FPS": "auto",
    "SPORTREEL_ULTRALYTICS_VID_STRIDE": "5",
    "SPORTREEL_EXPORT_EDL": "1",
    "SPORTREEL_ACTION_VALIDITY": "1",
    "QA_GATE": "false",
    "TMP_DIR": "/tmp/dtor",
}

_child: subprocess.Popen | None = None


def _log(message: str) -> None:
    print(f"[entrypoint] {message}", flush=True)


def _env(name: str) -> str:
    return os.getenv(name, "").strip()


def _sanitize_pg_url(url: str) -> str:
    if not url:
        return url
    u = urlparse(url)
    qs = parse_qs(u.query, keep_blank_values=True)
    clean_qs = {k: v for k, v in qs.items() if k not in PRISMA_ONLY_PARAMS}
    return urlunparse(u._replace(query=urlencode(clean_qs, doseq=True)))


def run_cmd(cmd: list[str], check: bool = True) -> int:
    global _child
    _log(f"$ {' '.join(cmd)}")
    _child = subprocess.Popen(cmd, cwd=ROOT)
    try:
        code = _child.wait()
    finally:
        _child = None
    if check and code != 0:
        raise SystemExit(code if code > 0 else 128 - code)
    return code


def script(name: str, *args: str, check: bool = True) -> int:
    code = run_cmd([sys.executable, f"scripts/{name}", *args], check=False)
    if check and code != 0:
        # Shown to the operator by finalize_unfinished_run.py: the container's log is not visible in the app.
        os.environ["JOB_FAILURE"] = f"{name} {' '.join(args)}".strip()
        raise SystemExit(code if code > 0 else 128 - code)
    return code


def _on_sigterm(_signum, _frame):
    # Cloud Run allows 10 seconds between SIGTERM and SIGKILL: stop the work, leave the time to the finalizers.
    os.environ["JOB_STATUS"] = "cancelled"
    if _child is not None:
        _child.kill()
    raise SystemExit(143)


def clean_settings() -> None:
    """Drop a byte order mark and line ends around a setting: a secret saved from a Windows file or console has them,
    and then no request that carries it can be sent."""
    for name, value in list(os.environ.items()):
        clean = value.strip("\ufeff\r\n")
        if clean != value:
            os.environ[name] = clean
            _log(f"{name}: removed invisible characters around the stored value")


def configure() -> str:
    """Connect the scripts to Cloud SQL and R2. Returns the database URL ('' when none is configured)."""
    clean_settings()
    os.environ["PYTHONPATH"] = os.pathsep.join(filter(None, [str(ROOT), os.getenv("PYTHONPATH", "")]))
    db_url = _sanitize_pg_url(_env("CLOUD_SQL_DATABASE_URL") or _env("DATABASE_URL"))
    if db_url:
        from integrations import postgrest_shim
        server = postgrest_shim.start(db_url, int(_env("POSTGREST_SHIM_PORT") or 0))
        # The pipeline's own client reads these; the driver rejects Prisma's connection parameters.
        os.environ["CLOUD_SQL_DATABASE_URL"] = os.environ["DATABASE_URL"] = db_url
        os.environ["DB_REST_URL"] = f"http://127.0.0.1:{server.server_address[1]}"
        os.environ["DB_REST_KEY"] = "cloud-sql-local"
        _log(f"Cloud SQL REST endpoint on {os.environ['DB_REST_URL']}")
    if _env("R2_ACCOUNT_ID"):
        os.environ.setdefault("STORAGE_BACKEND", "r2")
        if not _env("R2_ENDPOINT_URL"):
            os.environ["R2_ENDPOINT_URL"] = f"https://{_env('R2_ACCOUNT_ID')}.r2.cloudflarestorage.com"
    return db_url


def load_tracked_run(run_id: str) -> tuple[str, bool]:
    """(batch id, whether the run has a frozen manifest). The durable row decides, not the dispatch parameters."""
    from integrations.pg_client import PgClient
    row = PgClient().table("pipeline_runs").select("id,status,meta,input_files").eq("id", run_id).maybe_single().execute().data
    if not row:
        raise SystemExit(f"pipeline run {run_id} does not exist")
    batch_id = str((row.get("meta") or {}).get("batch_id") or "").strip()
    return batch_id, bool(row.get("input_files"))


def load_frozen_manifest(run_id: str) -> None:
    line = subprocess.run([sys.executable, "scripts/export_pipeline_input_manifest.py", run_id], cwd=ROOT,
                          check=True, capture_output=True, text=True).stdout.strip()
    name, _, value = line.partition("=")
    if name != "SPORTREEL_INPUT_MANIFEST_B64" or not value:
        raise SystemExit("frozen input manifest could not be read")
    os.environ[name] = value


def save_diagnostics(run_id: str) -> None:
    """Keep the run's reports: the container's disk disappears with it. Text reports only, never footage."""
    folder = Path(_env("TMP_DIR") or "/tmp/dtor") / "pipeline-debug"
    if _env("STORAGE_BACKEND") != "r2" or not folder.is_dir():
        return
    from integrations import r2_storage
    saved = 0
    for path in sorted(folder.rglob("*")):
        if path.is_file() and path.suffix in {".json", ".jsonl", ".log", ".txt"}:
            try:
                r2_storage.upload_object(str(path), f"metadata/diagnostics/{run_id}/{path.relative_to(folder)}")
                saved += 1
            except Exception as exc:  # noqa: BLE001 - reports must not change the outcome of the run
                _log(f"diagnostics not saved: {path.name}: {exc}")
    _log(f"saved {saved} diagnostic file(s) to metadata/diagnostics/{run_id}/")


def smoke(db_url: str) -> int:
    run_cmd(["ffmpeg", "-version"])
    run_cmd([sys.executable, "-c", "import torch, ultralytics, openvino, psycopg, boto3; print('IMPORTS_OK')"])
    script("preflight_yolo_weights.py")
    if db_url:
        script("check_qa_reedit_schema.py")
    if _env("R2_BUCKET"):
        script("check_storage_access.py")
    _log("SMOKE_OK")
    return 0


def run(run_id: str, batch_id: str, has_manifest: bool) -> int:
    script("preflight_yolo_weights.py")
    script("check_storage_access.py")
    script("check_gemini_access.py")
    script("check_qa_reedit_schema.py")
    if run_id and batch_id:
        if not has_manifest:
            raise SystemExit(f"run {run_id} belongs to batch {batch_id} but has no frozen input manifest")
        load_frozen_manifest(run_id)
    if _env("RESET").lower() == "true":
        full_clean = ["--full-clean"] if _env("FULL_CLEAN").lower() == "true" else []
        script("reset_and_rerun.py", "--reset-only", *full_clean)
    script("preflight_frozen_inputs.py", "--phase", "run")
    script("assert_cold_inference.py", "--prepare")
    code = run_cmd(["bash", "scripts/run_pipeline_with_diagnostics.sh"], check=False)
    if code == 0:
        code = script("verify_qa_reedit_tasks.py", check=False)
    script("print_run_diagnostics.py", check=False)
    save_diagnostics(run_id or "untracked")
    return code


def main() -> int:
    mode = _env("PIPELINE_MODE").lower() or "run"
    if mode not in {"run", "deliver", "qualify", "smoke"}:
        raise SystemExit(f"Unknown PIPELINE_MODE: {mode}")
    signal.signal(signal.SIGTERM, _on_sigterm)
    db_url = configure()
    if mode == "smoke":
        return smoke(db_url)

    table = "delivery_runs" if mode == "deliver" else "pipeline_runs"
    tracked = _env("DELIVERY_RUN_ID") if mode == "deliver" else _env("TRACKED_RUN_ID") or _env("PIPELINE_RUN_ID")
    batch_id, code = "", 1
    try:
        if int(_env("CLOUD_RUN_TASK_ATTEMPT") or 0) > 0:
            # Cloud Run repeats a failed task by default. A repeat would pay for the whole analysis again.
            _log("automatic retry refused; start a new run from the operator app")
            return 1
        if mode == "deliver":
            script("check_storage_access.py")
            code = run_cmd([sys.executable, "deliver.py"], check=False)
            return code
        for name, value in RUN_DEFAULTS.items():
            os.environ.setdefault(name, value)
        has_manifest = False
        if tracked:
            os.environ["PIPELINE_RUN_ID"] = os.environ["TRACKED_RUN_ID"] = tracked
            batch_id, has_manifest = load_tracked_run(tracked)
            os.environ["RAW_BATCH_ID"] = batch_id
        if mode == "qualify":
            script("preflight_yolo_weights.py")
            script("check_storage_access.py")
            script("assert_cold_inference.py", "--prepare")
            code = run_cmd(["bash", "scripts/run_pipeline_with_diagnostics.sh"], check=False)
            save_diagnostics(tracked or _env("SPORTREEL_QUALIFICATION_ID") or "qualification")
            return code
        code = run(tracked, batch_id, has_manifest)
        return code
    finally:
        # No-ops for a run that already recorded its own result.
        os.environ.setdefault("JOB_STATUS", "failure")
        script("finalize_unfinished_run.py", "--table", table, "--run-id", tracked, check=False)
        if batch_id:
            script("finalize_upload_batch.py", "--run-id", tracked, "--batch-id", batch_id, check=False)


if __name__ == "__main__":
    raise SystemExit(main())
