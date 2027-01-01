#!/usr/bin/env bash
# Browser test of the whole web app on this computer: the built app and API, a real PostgreSQL, Google's sign-in
# emulator and an S3 server in place of R2. Nothing here reaches a real account, bucket or database.
#
#   PGHOST=127.0.0.1 PGUSER=postgres e2e/run.sh [screenshots-dir]
#
# With E2E_FOOTAGE=<folder of videos>, the jobs that the app starts really run as well (e2e/full-run.cjs): upload,
# pipeline, review, delivery and the public clip. That needs the pipeline's own packages and GEMINI_API_KEY, and it costs
# money. With E2E_JOB_IMAGE=<image built from Dockerfile.pipeline> each job runs in that image, as on Cloud Run.
#
# Needs: PostgreSQL, Node 22, Java (sign-in emulator), ffmpeg, Python with boto3, moto[server] and psycopg,
# Playwright with Chromium, and "npm ci" done in mobile/ and web-api/.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
OUT="$(mkdir -p "${1:-$ROOT/.artifacts/e2e}" && cd "${1:-$ROOT/.artifacts/e2e}" && pwd)"
WORK="$(mktemp -d)"
PIDS=()
cleanup() { for pid in "${PIDS[@]}"; do kill "$pid" 2>/dev/null || true; done; rm -rf "$WORK"; }
trap cleanup EXIT

export PGHOST="${PGHOST:-127.0.0.1}" PGPORT="${PGPORT:-5432}" PGUSER="${PGUSER:-postgres}"
export E2E_BASE_URL=http://localhost:3101 E2E_JOBS_LOG="$OUT/jobs.log" E2E_AUTH_URL=http://127.0.0.1:9099
export DATABASE_URL="postgresql://sportreel_app@$PGHOST:$PGPORT/sportreel_e2e_test"
export FIREBASE_AUTH_EMULATOR_HOST=127.0.0.1:9099 FIREBASE_PROJECT_ID=demo-sportreel FIREBASE_TENANT_ID_SPORTREEL=demo-tenant
export R2_ENDPOINT_URL=http://127.0.0.1:9201 R2_ACCOUNT_ID=e2e R2_BUCKET=e2e R2_ACCESS_KEY_ID=e2e R2_SECRET_ACCESS_KEY=e2e
export AWS_ACCESS_KEY_ID=e2e AWS_SECRET_ACCESS_KEY=e2e AWS_EC2_METADATA_DISABLED=true STORAGE_BACKEND=r2
export OPERATOR_SECRET=e2e-operator-secret CLOUD_RUN_PIPELINE_JOB=projects/e2e/locations/local/jobs/pipeline
export NEXT_TELEMETRY_DISABLED=1 EXPO_NO_TELEMETRY=1 CI=1
export E2E_MAIL_LOG="$OUT/mail.log" RESEND_API_KEY=e2e
: > "$E2E_JOBS_LOG"; : > "$E2E_MAIL_LOG"; rm -f "$E2E_MAIL_LOG.down"

wait_for() { for _ in $(seq 120); do curl -s -o /dev/null "$1" && return; sleep 0.5; done; echo "$1 did not start" >&2; tail -20 "$2" >&2; exit 1; }

bash "$ROOT/web-api/scripts/prepare-test-db.sh" sportreel_e2e_test
# As in production, the app connects as a user that does not own the tables, so that missing permissions show up here.
psql -q -d postgres -c "ALTER ROLE sportreel_app LOGIN"
(cd "$ROOT/e2e" && exec npx -y firebase-tools@14.27.0 emulators:start --only auth --project demo-sportreel) > "$OUT/auth.log" 2>&1 & PIDS+=($!)
moto_server -H 127.0.0.1 -p 9201 > "$OUT/storage.log" 2>&1 & PIDS+=($!)

# The app is built with test settings, so it is assembled in a copy: the tracked web-api/public stays as it is.
(cd "$ROOT/mobile" && env EXPO_PUBLIC_API_BASE_URL="$E2E_BASE_URL" EXPO_PUBLIC_APP_DOMAIN=localhost:3101 \
  EXPO_PUBLIC_FIREBASE_API_KEY=fake-key EXPO_PUBLIC_FIREBASE_AUTH_DOMAIN=localhost EXPO_PUBLIC_FIREBASE_PROJECT_ID=demo-sportreel \
  EXPO_PUBLIC_FIREBASE_TENANT_ID_SPORTREEL=demo-tenant EXPO_PUBLIC_FIREBASE_AUTH_EMULATOR_URL="$E2E_AUTH_URL" \
  npx expo export --platform web --clear --output-dir .e2e-dist) > "$OUT/app-build.log" 2>&1 || { tail -30 "$OUT/app-build.log"; exit 1; }
mkdir -p "$WORK/web-api" "$WORK/mobile"
mv "$ROOT/mobile/.e2e-dist" "$WORK/mobile/dist"
tar -C "$ROOT/web-api" --exclude=./.next --exclude=./public --exclude=./node_modules -cf - . | tar -C "$WORK/web-api" -xf -
ln -s "$ROOT/web-api/node_modules" "$WORK/web-api/node_modules"
cd "$WORK/web-api"
npm run -s sync-spa
npm run -s build > "$OUT/web-build.log" 2>&1 || { tail -30 "$OUT/web-build.log"; exit 1; }

wait_for "$R2_ENDPOINT_URL" "$OUT/storage.log"
wait_for "$E2E_AUTH_URL" "$OUT/auth.log"
python3 "$ROOT/e2e/seed.py"
JOURNEYS=journeys.cjs
if [ -n "${E2E_FOOTAGE:-}" ]; then JOURNEYS=full-run.cjs; export E2E_RUN_JOB="$ROOT/e2e/run-job.sh"; fi
NODE_OPTIONS="--require $ROOT/e2e/fake-cloud-run.cjs" node node_modules/next/dist/bin/next start -p 3101 > "$OUT/web.log" 2>&1 & PIDS+=($!)
wait_for "$E2E_BASE_URL/api/health" "$OUT/web.log"
cd "$ROOT/web-api"
node "$ROOT/e2e/$JOURNEYS" "$OUT"
