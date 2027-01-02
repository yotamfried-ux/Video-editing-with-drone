#!/usr/bin/env bash
# Release steps of .github/workflows/deploy.yml. Runs only for the current head of main.
#   cloud_run.sh pipeline   point the pipeline job at the new image and prove it starts, or restore the old image
#   cloud_run.sh web        deploy without traffic, check the candidate, move traffic, or go back
set -euo pipefail
[[ "$GITHUB_REF" == refs/heads/main && "$GITHUB_SHA" =~ ^[a-f0-9]{40}$ ]]
[[ "$IMAGE" =~ ^[a-z0-9.-]+/[a-z0-9./_-]+@sha256:[0-9a-f]{64}$ ]]
scope=(--project="$GCP_PROJECT" --region="$GCP_REGION")

assert_current() {
  local latest
  latest="$(gh api "repos/$GITHUB_REPOSITORY/commits/main" --jq .sha)"
  [[ "$latest" == "$GITHUB_SHA" ]] || { echo '::error::A newer commit is on main; its own run releases it.'; exit 1; }
}

release_pipeline() {
  local previous job_image='value(spec.template.spec.template.spec.containers[0].image)'
  previous="$(gcloud run jobs describe "$PIPELINE_JOB" "${scope[@]}" --format="$job_image")"
  [[ -n "$previous" ]]
  assert_current
  # One attempt only: a repeat would pay for the whole analysis again, and the entrypoint refuses it.
  # Executions that are already running keep the image they started with.
  # Memory is also the temporary disk, which holds the footage and the reels of a run. 32 GB needs 8 CPUs.
  gcloud run jobs update "$PIPELINE_JOB" "${scope[@]}" --image="$IMAGE" --tasks=1 --max-retries=0 --cpu=8 --memory=32Gi \
    --task-timeout="$PIPELINE_TIMEOUT" --labels="commit-sha=$GITHUB_SHA" --quiet
  # Imports, model weights, database and storage; processes no footage and calls no paid API.
  if ! gcloud run jobs execute "$PIPELINE_JOB" "${scope[@]}" --update-env-vars=PIPELINE_MODE=smoke --wait --quiet; then
    echo "::error::The new pipeline image did not start. Restoring $previous."
    gcloud run jobs update "$PIPELINE_JOB" "${scope[@]}" --image="$previous" --quiet
    exit 1
  fi
  echo "- Pipeline job \`$PIPELINE_JOB\`: \`$IMAGE\`" >>"$GITHUB_STEP_SUMMARY"
}

service() { gcloud run services describe "$CLOUD_RUN_SERVICE" "${scope[@]}" --format=json; }
serving() {
  jq -er '[.status.traffic[] | select((.percent // 0) > 0)] |
    select(length==1 and .[0].percent==100) | .[0].revisionName | select(length>0)'
}
route_to() {
  gcloud run services update-traffic "$CLOUD_RUN_SERVICE" "${scope[@]}" --to-revisions="$1=100" "${@:2}" --quiet
}
verify_live() { # revision [commit]
  local current health
  for _ in 1 2 3 4 5; do
    if current="$(service | serving)" && [[ "$current" == "$1" ]] &&
      health="$(curl --connect-timeout 5 --max-time 20 -fsS "$PUBLIC_URL/api/health")" &&
      jq -e --arg sha "${2:-}" '.db=="ok" and ($sha=="" or .releaseSha==$sha)' <<<"$health" >/dev/null; then
      return 0
    fi
    sleep "${RETRY_SECONDS:-4}"
  done
  return 1
}

release_web() {
  local tag previous snapshot revision url current
  # Cloud Run allows 46 characters for the tag and the service name together; the run id in hex keeps it short and unique.
  tag="$(printf 'c%x-%s' "$GITHUB_RUN_ID" "$GITHUB_RUN_ATTEMPT")"
  previous="$(service | serving)" || { echo '::error::Expected one revision serving 100% of traffic.'; exit 1; }
  assert_current
  gcloud run deploy "$CLOUD_RUN_SERVICE" "${scope[@]}" --image="$IMAGE" --no-traffic --tag="$tag" --quiet \
    --labels="commit-sha=$GITHUB_SHA" \
    --update-env-vars="RELEASE_SHA=$GITHUB_SHA,CLOUD_RUN_PIPELINE_JOB=projects/$GCP_PROJECT/locations/$GCP_REGION/jobs/$PIPELINE_JOB,FIREBASE_PROJECT_ID=$FIREBASE_PROJECT_ID,FIREBASE_TENANT_ID_SPORTREEL=$FIREBASE_TENANT_ID_SPORTREEL"

  snapshot="$(service)"
  [[ "$(serving <<<"$snapshot")" == "$previous" ]] || { echo '::error::Traffic moved during the release.'; exit 1; }
  revision="$(jq -er --arg tag "$tag" '.status.traffic[] | select(.tag==$tag) | .revisionName' <<<"$snapshot")"
  url="$(jq -er --arg tag "$tag" '.status.traffic[] | select(.tag==$tag) | .url' <<<"$snapshot")"
  [[ "$revision" != "$previous" && "$url" =~ ^https://[a-z0-9.-]+\.run\.app$ ]]

  # Until this passes, users stay on the previous revision.
  python3 scripts/live_check.py "$url" --expected-sha "$GITHUB_SHA" --evidence "$RUNNER_TEMP/candidate-check.json" || {
    echo "::error::The candidate failed its checks. $previous still serves all traffic."
    gcloud run services update-traffic "$CLOUD_RUN_SERVICE" "${scope[@]}" --remove-tags="$tag" --quiet || true
    exit 1
  }
  assert_current
  # A lost response can mean that the change was applied, so the state decides, not the exit code.
  route_to "$revision" --remove-tags="$tag" || echo '::warning::The traffic command reported an error; checking the live state.'
  if ! verify_live "$revision" "$GITHUB_SHA"; then
    current="$(service | serving)" || { echo '::error::Unknown traffic split. Inspect now.'; exit 1; }
    if [[ "$current" == "$revision" ]]; then
      echo "::error::The public address failed after the switch. Restoring $previous."
      route_to "$previous"
      verify_live "$previous" || { echo '::error::The rollback is not verified. Inspect now.'; exit 1; }
    fi
    exit 1
  fi
  {
    echo "- Web service: revision \`$revision\` at $PUBLIC_URL"
    echo "- Previous revision, for a manual rollback: \`$previous\`"
  } >>"$GITHUB_STEP_SUMMARY"
}

case "${1:-}" in
  pipeline) release_pipeline ;;
  web) release_web ;;
  *) echo 'usage: cloud_run.sh pipeline|web' >&2; exit 2 ;;
esac
