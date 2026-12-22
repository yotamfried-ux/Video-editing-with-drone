# Video-editing-with-drone (SportReel / SportReel Studio) Infrastructure Contract (Canonical)

**Last Verified:** 2026-12-11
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
| Payments / Email / AI | Stripe + Resend + Gemini API | STRIPE_*, RESEND_*, GEMINI_API_KEY | `ACTIVE` |
| Secrets | Google Secret Manager | 24 secrets in sportreel-test-lab | `ACTIVE` |

---

## 2. Retired / Superseded Providers

- **Render** (`RETIRED`): Replaced by Cloud Run in sportreel-test-lab.
- **Supabase** (`RETIRED`): sportreel Supabase DB migrated to Cloud SQL sportreel_db (27/27 tables).
- **Vercel** (`RETIRED`): Replaced by Cloud Run.
- **Upstash Redis** (`RETIRED`): Deleted on Upstash.

---

## 3. Verification & Deployment Procedures

- Staging URLs: `https://video-editing-with-drone-staging-fmgnh3sbfa-uc.a.run.app` (HTTP 200) and `https://sportreel-studio-staging-fmgnh3sbfa-uc.a.run.app` (HTTP 403 auth gate).
- CI: `cloudbuild.yaml` + GitHub Actions.

### Pipeline job contract (`scripts/cloud_run_pipeline_entrypoint.py`, image `Dockerfile.pipeline`)

- The web service starts the job when `CLOUD_RUN_PIPELINE_JOB` is set; without it, it falls back to GitHub Actions. Its service account needs `run.jobs.runWithOverrides` on the job.
- `PIPELINE_MODE`: `run` (needs `TRACKED_RUN_ID`; optional `RESET`, `FULL_CLEAN`), `deliver` (needs `DELIVERY_RUN_ID`, `DELIVERY_APPROVED_FILE_ID`, `DELIVERY_APPROVED_FILE_NAME`), `qualify`, `smoke`.
- Configure the job with one task and `--max-retries=0`: a retried attempt is refused, because the run is already finalized. The task timeout must cover a whole batch.
- Published reels: R2 `reels/<date>/`. Run diagnostics: R2 `metadata/diagnostics/<run_id>/`.
- Browser uploads go straight to R2, so the web app's origin must be in the bucket's CORS rules. The Cloud Run staging origin `https://video-editing-with-drone-staging-fmgnh3sbfa-uc.a.run.app` was added to bucket `sportreel` on 2026-12-22 (GET, PUT, HEAD; exposes ETag). A new domain needs its own rule before cutover.
- These settings come from the code; the live job configuration has not been verified against them.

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
- `CLOUD_RUN_PIPELINE_JOB` (web service)

---

## 5. Evidence & Migration History

- gcloud run services list --project=sportreel-test-lab
- gcloud run jobs list --project=sportreel-test-lab
- gcloud secrets list --project=sportreel-test-lab

---

## 6. Unresolved Questions / Limitations

- Provision/verify production Cloudflare R2 bucket before domain cutover (studio.d2ryf.com / sportreel.d2ryf.com).
- Verify that the live pipeline job uses `--max-retries=0`, a sufficient task timeout and an image built from the current code, and that the web service has `CLOUD_RUN_PIPELINE_JOB` and permission to run it.
