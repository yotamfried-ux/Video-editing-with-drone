#!/usr/bin/env bash
# One-time setup of automatic releases (docs/infrastructure/DEPLOY.md). Run it as the project owner in Google Cloud Shell:
#
#   bash scripts/setup_cloud_release.sh          shows what is missing, changes nothing
#   bash scripts/setup_cloud_release.sh --apply  creates what is missing
#
# Safe to run again. It creates no key, prints no secret value, deletes nothing and does not deploy.
set -euo pipefail

PROJECT="${GCP_PROJECT:-sportreel-test-lab}"
DB_PROJECT="${GCP_DB_PROJECT:-d2r-management}"
REGION="${GCP_REGION:-us-central1}"
SERVICE="${CLOUD_RUN_SERVICE:-video-editing-with-drone-staging}"
JOB="${PIPELINE_JOB:-sportreel-pipeline-runner}"
IMAGES="cloud-run-source-deploy"
DB_SECRET="sportreel-database-url"
REPO="yotamfried-ux/Video-editing-with-drone"
POOL="github"
PROVIDER="video-editing"
SA="github-deployer@${PROJECT}.iam.gserviceaccount.com"
CONDITION="assertion.repository == '${REPO}' && assertion.ref == 'refs/heads/main'"

APPLY=0
case "${1:-}" in
  --apply) APPLY=1 ;;
  "") ;;
  *) echo "Usage: $0 [--apply]" >&2; exit 2 ;;
esac

MISSING=0
ok() { echo "ok       $1"; }
# change <what> <command...>: runs the command with --apply, otherwise only reports.
change() {
  local what="$1"; shift
  if [ "$APPLY" = 1 ]; then
    local output
    if ! output="$("$@" 2>&1 >/dev/null)"; then
      echo "FAILED   $what" >&2; echo "$output" | tail -5 >&2; exit 1
    fi
    echo "created  $what"
  else
    echo "missing  $what"; MISSING=$((MISSING + 1))
  fi
}
g() { gcloud --project="$PROJECT" --quiet "$@"; }
# has_role <member> <role> <get-iam-policy command...>
has_role() {
  local member="$1" role="$2"; shift 2
  "$@" --format=json 2>/dev/null | MEMBER="$member" ROLE="$role" python3 -c '
import json, os, sys
try: policy = json.load(sys.stdin)
except ValueError: sys.exit(1)
sys.exit(0 if any(b["role"] == os.environ["ROLE"] and os.environ["MEMBER"] in b.get("members", []) and not b.get("condition")
                  for b in policy.get("bindings", [])) else 1)'
}
# grant <what> <member> <role> <gcloud group and resource words...>: add-iam-policy-binding when the role is missing.
grant() {
  local what="$1" member="$2" role="$3" group="$4"; shift 4
  local condition=()
  [ "$group" = projects ] && condition=(--condition=None)
  # shellcheck disable=SC2086
  if has_role "$member" "$role" gcloud --quiet $group get-iam-policy "$@"; then ok "$what"
  else change "$what" gcloud --quiet $group add-iam-policy-binding "$@" --member="$member" --role="$role" ${condition[@]+"${condition[@]}"}; fi
}

NUMBER="$(gcloud projects describe "$PROJECT" --format='value(projectNumber)')" ||
  { echo "No access to project $PROJECT. Sign in with the owner's account." >&2; exit 1; }

echo "== Services"
ENABLED="$(g services list --enabled --format='value(config.name)')"
for api in iam iamcredentials sts run artifactregistry secretmanager sqladmin; do
  if grep -qx "$api.googleapis.com" <<<"$ENABLED"; then ok "$api"; else change "$api" g services enable "$api.googleapis.com"; fi
done

echo "== Sign-in from GitHub (no key)"
if g iam workload-identity-pools describe "$POOL" --location=global >/dev/null 2>&1; then ok "pool $POOL"
else change "pool $POOL" g iam workload-identity-pools create "$POOL" --location=global --display-name="GitHub Actions"; fi
if CURRENT="$(g iam workload-identity-pools providers describe "$PROVIDER" --workload-identity-pool="$POOL" --location=global --format='value(attributeCondition)' 2>/dev/null)"; then
  [ "$CURRENT" = "$CONDITION" ] ||
    { echo "Provider $PROVIDER exists with another condition. Nothing was changed. Condition: $CURRENT" >&2; exit 1; }
  ok "provider $PROVIDER"
else
  change "provider $PROVIDER" g iam workload-identity-pools providers create-oidc "$PROVIDER" --workload-identity-pool="$POOL" --location=global \
    --issuer-uri="https://token.actions.githubusercontent.com" \
    --attribute-mapping="google.subject=assertion.sub,attribute.repository=assertion.repository,attribute.ref=assertion.ref" \
    --attribute-condition="$CONDITION"
fi
if g iam service-accounts describe "$SA" >/dev/null 2>&1; then ok "service account github-deployer"
else
  change "service account github-deployer" g iam service-accounts create github-deployer --display-name="GitHub releases"
  # A new account is not visible to IAM immediately.
  if [ "$APPLY" = 1 ]; then for _ in $(seq 1 12); do g iam service-accounts describe "$SA" >/dev/null 2>&1 && break; sleep 5; done; sleep 10; fi
fi

echo "== Permissions"
service_field() { g run services describe "$SERVICE" --region="$REGION" --format="$1"; }
job_field() { g run jobs describe "$JOB" --region="$REGION" --format="$1"; }
WEB_SA="$(service_field 'value(spec.template.spec.serviceAccountName)')"
JOB_SA="$(job_field 'value(spec.template.spec.template.spec.serviceAccountName)')"
WEB_SA="${WEB_SA:-${NUMBER}-compute@developer.gserviceaccount.com}"
JOB_SA="${JOB_SA:-${NUMBER}-compute@developer.gserviceaccount.com}"
DEPLOYER="serviceAccount:$SA"
grant "GitHub may use the deployer" \
  "principalSet://iam.googleapis.com/projects/$NUMBER/locations/global/workloadIdentityPools/$POOL/attribute.repository/$REPO" \
  roles/iam.workloadIdentityUser "iam service-accounts" "$SA" --project="$PROJECT"
grant "deployer: Cloud Run" "$DEPLOYER" roles/run.developer projects "$PROJECT"
for account in $(printf '%s\n' "$WEB_SA" "$JOB_SA" | sort -u); do
  grant "deployer: run as ${account%%@*}" "$DEPLOYER" roles/iam.serviceAccountUser "iam service-accounts" "$account" --project="$PROJECT"
done
grant "deployer: images" "$DEPLOYER" roles/artifactregistry.writer "artifacts repositories" "$IMAGES" --location="$REGION" --project="$PROJECT"
grant "deployer: database address" "$DEPLOYER" roles/secretmanager.secretAccessor secrets "$DB_SECRET" --project="$PROJECT"
grant "deployer: database connection" "$DEPLOYER" roles/cloudsql.client projects "$DB_PROJECT"
grant "web service may start the pipeline" "serviceAccount:$WEB_SA" roles/run.developer "run jobs" "$JOB" --region="$REGION" --project="$PROJECT"

echo "== Pipeline job: e-mails after a delivery"
env_names() { python3 -c '
import json, sys
def walk(o):
    if isinstance(o, dict):
        for k, v in o.items():
            if k == "env" and isinstance(v, list):
                for e in v:
                    r = ((e.get("valueFrom") or {}).get("secretKeyRef") or {})
                    print(e.get("name"), r.get("name", ""), r.get("key", ""))
            else: walk(v)
    elif isinstance(o, list):
        for v in o: walk(v)
walk(json.load(sys.stdin))'; }
WEB_ENV="$(service_field json | env_names)"
JOB_ENV="$(job_field json | env_names)"
URL="$(service_field 'value(status.url)')"
if grep -q '^SPORTREEL_NOTIFICATION_API ' <<<"$JOB_ENV"; then ok "SPORTREEL_NOTIFICATION_API"
else change "SPORTREEL_NOTIFICATION_API" g run jobs update "$JOB" --region="$REGION" --update-env-vars="SPORTREEL_NOTIFICATION_API=$URL/api/operator/delivery-notify"; fi
read -r _ OPERATOR_SECRET_NAME OPERATOR_SECRET_VERSION <<<"$(grep '^OPERATOR_SECRET ' <<<"$WEB_ENV" || echo 'OPERATOR_SECRET  ')"
NOTES=()
if [ -n "${OPERATOR_SECRET_NAME:-}" ]; then
  grant "pipeline job: operator secret" "serviceAccount:$JOB_SA" roles/secretmanager.secretAccessor secrets "$OPERATOR_SECRET_NAME" --project="$PROJECT"
  if grep -q '^OPERATOR_SECRET ' <<<"$JOB_ENV"; then ok "OPERATOR_SECRET"
  else change "OPERATOR_SECRET" g run jobs update "$JOB" --region="$REGION" --update-secrets="OPERATOR_SECRET=$OPERATOR_SECRET_NAME:${OPERATOR_SECRET_VERSION:-latest}"; fi
else
  NOTES+=("The web service does not read OPERATOR_SECRET from Secret Manager, so the pipeline job did not get it. Delivery e-mails stay off.")
fi
grep -q '^RESEND_API_KEY ' <<<"$WEB_ENV" || NOTES+=("The web service has no RESEND_API_KEY, so no e-mail is sent.")

echo
for note in ${NOTES[@]+"${NOTES[@]}"}; do echo "NOTE: $note"; done
if [ "$APPLY" = 0 ]; then
  echo "$MISSING item(s) missing. Nothing was changed. Run again with --apply to create them."
else
  plain() { service_field json | NAME="$1" python3 -c '
import json, os, sys
for c in json.load(sys.stdin)["spec"]["template"]["spec"]["containers"]:
    for e in c.get("env", []):
        if e.get("name") == os.environ["NAME"] and "value" in e: print(e["value"])'; }
  FIREBASE_PROJECT="$(plain FIREBASE_PROJECT_ID)"; TENANT="$(plain FIREBASE_TENANT_ID_SPORTREEL)"
  cat <<TXT
Google Cloud is ready. Now in GitHub: https://github.com/$REPO/settings/secrets/actions

Secrets (New repository secret):
  GCP_WIF_PROVIDER            projects/$NUMBER/locations/global/workloadIdentityPools/$POOL/providers/$PROVIDER
  GCP_DEPLOYER_SA             $SA
  PRODUCTION_OPERATOR_SECRET  the password you use to open the operator screens

Variables (New repository variable, https://github.com/$REPO/settings/variables/actions):
  EXPO_PUBLIC_FIREBASE_PROJECT_ID           ${FIREBASE_PROJECT:-from the Firebase console}
  EXPO_PUBLIC_FIREBASE_TENANT_ID_SPORTREEL  ${TENANT:-from Identity Platform, Tenants}
  EXPO_PUBLIC_FIREBASE_AUTH_DOMAIN          ${FIREBASE_PROJECT:-<project>}.firebaseapp.com
  EXPO_PUBLIC_FIREBASE_API_KEY              Firebase console, Project settings, your web app, apiKey
TXT
fi
