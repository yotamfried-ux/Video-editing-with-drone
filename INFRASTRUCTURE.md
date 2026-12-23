# Video-editing-with-drone (SportReel / SportReel Studio) Infrastructure Contract (Canonical)

**Last Verified:** 2026-12-23 (addresses, release, bucket CORS; the rest 2026-12-11)
**Classification:** `MIGRATED`
**Purpose:** SportReel & SportReel Studio video processing, editing, and delivery (studio.d2ryf.com / sportreel.d2ryf.com).
**GCP Project(s):** `sportreel-test-lab`, `d2r-management`

---

## 1. Verified Current Architecture

| Layer | Provider / Service | Resource / Details | Status |
| :--- | :--- | :--- | :--- |
| Application Hosting | Google Cloud Run | video-editing-with-drone-staging, sportreel-studio-staging (us-central1) | `ACTIVE` |
| Pipeline Jobs | Google Cloud Run Jobs | sportreel-pipeline-runner, pg-migrator | `ACTIVE` |
| Database | Google Cloud SQL (PostgreSQL) | d2r-shared-pg / sportreel_db (27 tables, cross-project in d2r-management) | `ACTIVE_SHARED` |
| Object / Video Storage | Cloudflare R2 + Google Drive | R2_* ($0 egress), APPROVED_FOLDER_ID, REVIEW_FOLDER_ID | `ACTIVE` |
| Sign-in | Firebase Identity Platform | One tenant for SportReel (`FIREBASE_TENANT_ID_SPORTREEL`) | `ACTIVE` |
| Payments / Email / AI | Stripe + Resend + Gemini API | STRIPE_*, RESEND_*, GEMINI_API_KEY | `ACTIVE` |
| Secrets | Google Secret Manager | 24 secrets in sportreel-test-lab | `ACTIVE` |

---

## 2. Providers

Only the providers in the table above are in use. Do not initialize any other hosting, database, authentication or cache provider, even if an old document or commit refers to one.

---

## 3. Verification & Deployment Procedures

- Public address: `https://sportreel.d2ryf.com`, served by `video-editing-with-drone-staging` (verified 2026-12-23: same `releaseSha` as the staging URL). `https://studio.d2ryf.com` leads to Google and answers 403 without an entry code.
- Staging URLs: `https://video-editing-with-drone-staging-fmgnh3sbfa-uc.a.run.app` (HTTP 200) and `https://sportreel-studio-staging-fmgnh3sbfa-uc.a.run.app` (HTTP 403 auth gate).
- CI: GitHub Actions. `cloudbuild.yaml` runs the Python tests.
- Client: a web app only. `mobile/` holds its source (Expo web); there is no Android or iOS build. Browser test of the whole app: `e2e/run.sh`, workflow `Web App E2E`.
- Releases: `.github/workflows/deploy.yml` on every merge to `main`. Setup, order of steps and rollback: [docs/infrastructure/DEPLOY.md](docs/infrastructure/DEPLOY.md).
- Live checks of any address: `scripts/live_check.py`, `scripts/live_browser_check.cjs` and the `Live check` workflow. All read-only.
- `sportreel-studio-staging` is not released from here: the entry point it runs with is not in this repository.

### Pipeline job contract (`scripts/cloud_run_pipeline_entrypoint.py`, image `Dockerfile.pipeline`)

- The web service starts the job when `CLOUD_RUN_PIPELINE_JOB` is set; without it, it falls back to GitHub Actions. Its service account needs `run.jobs.runWithOverrides` on the job.
- `PIPELINE_MODE`: `run` (needs `TRACKED_RUN_ID`; optional `RESET`, `FULL_CLEAN`), `deliver` (needs `DELIVERY_RUN_ID`, `DELIVERY_APPROVED_FILE_ID`, `DELIVERY_APPROVED_FILE_NAME`), `qualify`, `smoke`.
- Configure the job with one task and `--max-retries=0`: a retried attempt is refused, because the run is already finalized. The task timeout must cover a whole batch.
- Published reels: R2 `reels/<date>/`. Run diagnostics: R2 `metadata/diagnostics/<run_id>/`.
- Browser uploads go straight to R2, so the web app's origin must be in the bucket's CORS rules. Bucket `sportreel` allows exactly three origins (2026-12-23): `https://sportreel.d2ryf.com` and `https://video-editing-with-drone-staging-fmgnh3sbfa-uc.a.run.app` (GET, PUT, HEAD; exposes ETag), and `https://studio.d2ryf.com` (GET, HEAD). A new domain needs its own rule before cutover.
- Every release sets one task, `--max-retries=0`, the timeout and the image on the live job, then runs it once in `smoke` mode.

---

## 4. Required Environment Variable Names (No Values)

- `CLOUD_SQL_DATABASE_URL`
- `APP_DOMAIN`
- `OPERATOR_SECRET`
- `STUDIO_TOKEN`
- `R2_ACCOUNT_ID`
- `R2_BUCKET`
- `R2_ACCESS_KEY_ID`
- `R2_SECRET_ACCESS_KEY`
- `STRIPE_SECRET_KEY`
- `STRIPE_WEBHOOK_SECRET`
- `RESEND_API_KEY`
- `GEMINI_API_KEY`
- `FIREBASE_PROJECT_ID`
- `FIREBASE_TENANT_ID_SPORTREEL`
- `CLOUD_RUN_PIPELINE_JOB` (web service)

---

## 5. Evidence & Migration History

- gcloud run services list --project=sportreel-test-lab
- gcloud run jobs list --project=sportreel-test-lab
- gcloud secrets list --project=sportreel-test-lab

---

## 6. Unresolved Questions / Limitations

- The first release passed on 2026-12-23 (commit `8ce1d04`; 23 of 23 live checks and 6 of 6 browser checks). A whole run from an upload on the site to a finished reel was not tested there, nor was the web service's permission to start the pipeline job.
- `sportreel-studio-staging` is not updated by a release (see section 3): which version it runs is unknown from this repository.
- `Security Qualification` failed on `main` up to `8ce1d04`. The causes are fixed (2026-12-23): vulnerable packages, the pipeline container running as root, and five CodeQL findings. It runs only on `main`, weekly or by hand, so the first run after the merge is the proof.
