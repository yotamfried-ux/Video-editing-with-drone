#!/usr/bin/env bash
# One pipeline or delivery job, as Cloud Run would start it: a fresh copy of the code with the settings of the job plus
# those that the web app sent (their names are the arguments). Started by fake-cloud-run.cjs.
set -euo pipefail
WORK=""
# full-run.cjs waits for this line: the job still saves its reports after the run has its result.
trap 'code=$?; rm -rf "$WORK"; echo "JOB ENDED $code"' EXIT
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
# Cloud Run sets this name; the cold-start gate removes files only there, and here only in the copy.
export CLOUD_RUN_JOB=sportreel-pipeline-runner
SETTINGS=(CLOUD_RUN_JOB DATABASE_URL STORAGE_BACKEND R2_ENDPOINT_URL R2_ACCOUNT_ID R2_BUCKET R2_ACCESS_KEY_ID R2_SECRET_ACCESS_KEY GEMINI_API_KEY
  GEMINI_MODEL SPORTREEL_LLM_BUDGET_USD SPORTREEL_LLM_DOWNSTREAM_RESERVE_USD ANALYSIS_WORKERS OPERATOR_SECRET "$@")
if [ -n "${E2E_JOB_IMAGE:-}" ]; then
  args=(); for name in "${SETTINGS[@]}"; do if [ -n "${!name:-}" ]; then args+=(-e "$name"); fi; done
  docker run --rm --network host "${args[@]}" "$E2E_JOB_IMAGE"
  exit
fi
WORK="$(mktemp -d)"
(cd "$ROOT" && git ls-files -z -- ':!web-api' ':!mobile' ':!annotation-studio' ':!docs' | tar --null -T - -cf -) | tar -C "$WORK" -xf -
cd "$WORK"
TMP_DIR="$WORK/tmp" python3 scripts/cloud_run_pipeline_entrypoint.py
