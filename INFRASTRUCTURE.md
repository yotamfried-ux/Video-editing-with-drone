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

---

## 5. Evidence & Migration History

- gcloud run services list --project=sportreel-test-lab
- gcloud run jobs list --project=sportreel-test-lab
- gcloud secrets list --project=sportreel-test-lab

---

## 6. Unresolved Questions / Limitations

- Provision/verify production Cloudflare R2 bucket before domain cutover (studio.d2ryf.com / sportreel.d2ryf.com).
