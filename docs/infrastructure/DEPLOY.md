# Deployment to Google Cloud

`.github/workflows/deploy.yml` releases every merge to `main` (documentation-only merges excepted). It can also be started by hand from the Actions tab.

| Step | What happens | If it fails |
|---|---|---|
| preflight | Configuration present, commit is the head of `main`, not already live | Nothing was changed |
| verify | App and API type checks and tests, database tests on a fresh PostgreSQL, operator access test | Nothing was changed |
| build | Web image (`web-api/Dockerfile`, includes the app's web build) and pipeline image (`Dockerfile.pipeline`) | Nothing was changed |
| migrations | `scripts/apply_upload_release_migrations.py --since 20261218`, recorded in `public.sportreel_release_migrations` | The failed file is rolled back. A pending file that needs the owner stops the release: see [Database migrations](#database-migrations) |
| pipeline job | New image, one task, no automatic retry, then a `smoke` execution (no footage, no paid API) | The previous image is restored |
| web service | New revision without traffic, `scripts/live_check.py` against it, then all traffic | Users stay on, or return to, the previous revision |
| live tests | `scripts/live_check.py` and `scripts/live_browser_check.cjs` against the public address | The run is marked failed |

Migrations are not undone by a rollback, so a migration must keep the previous version working. The one exception is `20261222010000_pricing_agorot.sql`: it changes prices from shekels to agorot, and between that step and the traffic switch the previous version shows them wrongly. Expect this once, for a few minutes, on the first release.

## One-time setup

The project owner opens [Google Cloud Shell](https://shell.cloud.google.com) and runs:

```bash
git clone --branch main https://github.com/yotamfried-ux/Video-editing-with-drone && cd Video-editing-with-drone
bash scripts/setup_cloud_release.sh          # shows what is missing, changes nothing
bash scripts/setup_cloud_release.sh --apply  # does steps 1 to 4 and prints the values for steps 5 and 6
```

The steps, for reference:

No key is stored in GitHub: the workflow signs in with Workload Identity Federation.

1. **Provider.** A workload identity pool and an OIDC provider for `https://token.actions.githubusercontent.com`. Attribute condition: `assertion.repository == 'yotamfried-ux/Video-editing-with-drone' && assertion.ref == 'refs/heads/main'`.
2. **Deployer service account** in `sportreel-test-lab`, with `roles/iam.workloadIdentityUser` for that repository's principal set, and:
   - `roles/run.developer` on the project;
   - `roles/iam.serviceAccountUser` on the service accounts that the web service and the pipeline job run as;
   - `roles/artifactregistry.writer` on the `cloud-run-source-deploy` repository;
   - `roles/secretmanager.secretAccessor` on `sportreel-database-url`;
   - `roles/cloudsql.client` on the project `d2r-management`.
3. **Web service account:** `roles/run.developer` on the job `sportreel-pipeline-runner`, so that the operator app can start it with per-run settings.
4. **Web service account in the Firebase project** (`d2r-management`): a custom role with `firebaseauth.users.get`, `firebaseauth.users.delete` and `firebaseauth.users.sendEmail`, granted on the SportReel tenant only, because other apps share the project. Without `get` the service cannot check any sign-in, so nobody can save a name, ask for support or see what they bought. `/api/health` then reports `signIn: error`, and a release stops before it gets traffic.
5. **Secret values:** save them without a byte order mark or line end (PowerShell's `Out-File` and `>` add them). The pipeline job removes both; the web service does not.
6. **Pipeline job settings:** `SPORTREEL_NOTIFICATION_API` = `https://<host>/api/operator/delivery-notify` and `OPERATOR_SECRET` (from Secret Manager). Set both: the job uses them to have the web service send e-mails after a delivery. The web service needs `RESEND_API_KEY`.
7. **GitHub secrets:** `GCP_WIF_PROVIDER` (full provider resource name), `GCP_DEPLOYER_SA` (e-mail), `PRODUCTION_OPERATOR_SECRET` (for the read-only operator checks).
8. **GitHub variables** (public values, from the Firebase console's web app configuration): `EXPO_PUBLIC_FIREBASE_API_KEY`, `EXPO_PUBLIC_FIREBASE_AUTH_DOMAIN`, `EXPO_PUBLIC_FIREBASE_PROJECT_ID`, `EXPO_PUBLIC_FIREBASE_TENANT_ID_SPORTREEL`.
9. **GitHub environment** `production`. Add a required reviewer if releases should wait for approval.

Optional variables, with their defaults in the workflow: `GCP_PROJECT`, `GCP_REGION`, `CLOUD_RUN_SERVICE`, `PIPELINE_JOB`, `PIPELINE_TIMEOUT`, `PUBLIC_URL`, `ARTIFACT_REGISTRY`. After the domain cutover set `PUBLIC_URL` to the public domain.

Other workflows that reach the database use the same sign-in through `.github/actions/gcp-database`. The provider accepts `main` only, so those workflows run from `main` only.

## Database migrations

The application's database user (`sportreel_app`) does not own the tables. A new table therefore needs a policy for it (see `20270101000000_app_role_access.sql`), and a release cannot change tables: it only checks in `public.sportreel_release_migrations` that every migration was applied. The owner of the tables applies new ones, before the release.

1. Write them as one SQL file, a single transaction that is safe to run again:

   ```bash
   python3 scripts/apply_upload_release_migrations.py --since 20261218 --write-owner-sql database/owner/first_release.sql
   ```

2. Run that file in `sportreel_db` as the owner, for example with `gcloud sql import sql d2r-shared-pg gs://<bucket>/first_release.sql --project=d2r-management --database=sportreel_db --user=<owner>`.
3. Start the release again.

`scripts/test_release_migrations_owner.py` checks the file against a real PostgreSQL.

## Sign-in e-mails

`POST /api/auth/email` sends the confirmation and new-password messages through Resend, in the design of `web-api/src/lib/email-template.ts`. They come from `RESEND_FROM_EMAIL`, or `auth@sportreel.d2ryf.com` when it is not set. It needs all three:

- `RESEND_API_KEY` on the web service, from the Resend account in which the sender's domain is verified;
- that domain verified in Resend, with click tracking off, because it would rewrite the one-time links;
- the Firebase role of step 4 above.

When one is missing the route answers 503, logs `Sign-in email not sent` with the reason, and the app has Firebase send its own plain message, which often lands in spam. So sign-up keeps working, but check that log after a change here.

## Check a deployed address

```bash
python3 scripts/live_check.py https://<host>
node scripts/live_browser_check.cjs https://<host> ./screens
```

Both only read. With `OPERATOR_SECRET` set, the first one also reads the operator screens' data.

## Run the live pipeline on a few videos

The workflow `live-pipeline-run.yml` is started by hand, from `main`. `inspect` lists the latest runs with their errors and fetches the text reports of one; it only reads. `run` uploads the three archive videos of `e2e/live_footage.json` through the site, starts the live pipeline and checks that its drafts play. `retry` does the same for the failed run in `run_id`, on the videos already uploaded. It costs model money (the live job has no spending cap) and leaves its upload, run and drafts for the operator. It approves, publishes and deletes nothing.

## Light copies of drafts

The review screen plays a 720p copy from `previews/review/`, which the pipeline makes with each draft. The workflow `review-copies.yml`, started by hand from `main`, makes it for drafts that have none. The 4K draft is unchanged, and it is what gets approved and delivered.

## Size of a run

The pipeline job has 8 CPUs and 32 GB of memory, set at each release. Cloud Run keeps temporary files in memory, so one run holds up to about 14 GB of footage and refuses more before it pays for anything. A source whose reel could not be rendered stays waiting.

## Manual rollback

```bash
gcloud run services update-traffic video-editing-with-drone-staging \
  --project=sportreel-test-lab --region=us-central1 --to-revisions=<previous-revision>=100
```

The previous revision's name is in the summary of every release run.
