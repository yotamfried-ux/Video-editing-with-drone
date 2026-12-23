#!/usr/bin/env bash
# Tells GitHub Actions to hide database secrets in the job log. Run it directly in a workflow step.
#
#   mask_database_secrets.sh                                 SOURCE_DATABASE_URL and its password, before their use
#   mask_database_secrets.sh --from-env-file "$GITHUB_ENV"   what serve_database_endpoint.py exported
set -euo pipefail

mask() { [ -z "$1" ] || printf '::add-mask::%s\n' "$1"; }

mask_url() {
  local login="${1#*://}" password=""
  mask "$1"
  login="${login%@*}"
  case "$login" in *:*) password="${login#*:}" ;; esac
  mask "$password"
  # The log can also show the password without its percent encoding.
  case "$password" in *%*) password="${password//\\/\\\\}"; mask "$(printf '%b' "${password//%/\\x}")" ;; esac
}

if [ "${1:-}" = "--from-env-file" ]; then
  mask_url "$(sed -n 's/^DATABASE_URL=//p' "$2" | tail -n 1)"
  mask "$(sed -n 's/^DB_REST_KEY=//p' "$2" | tail -n 1)"
else
  mask_url "$SOURCE_DATABASE_URL"
fi
