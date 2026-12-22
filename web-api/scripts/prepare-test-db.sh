#!/usr/bin/env bash
# Builds an empty SportReel database for tests from the repository migrations.
#
#   PGHOST=127.0.0.1 PGPORT=5432 PGUSER=postgres web-api/scripts/prepare-test-db.sh sportreel_test
#
# DROPS and recreates the named database, so it only accepts a local server and a name ending in "_test".
set -euo pipefail
DB="${1:-sportreel_test}"
case "$DB" in *_test) ;; *) echo "Refusing: database name must end in _test" >&2; exit 1 ;; esac
case "${PGHOST:-127.0.0.1}" in 127.0.0.1|localhost|/*) ;; *) echo "Refusing: PGHOST is not local" >&2; exit 1 ;; esac
export PGHOST="${PGHOST:-127.0.0.1}" PGUSER="${PGUSER:-postgres}" PGOPTIONS="-c client_min_messages=error"
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"

psql -q -d postgres -c "DROP DATABASE IF EXISTS \"$DB\"" -c "CREATE DATABASE \"$DB\""
# What the migrations expect from their original Supabase host.
psql -q -v ON_ERROR_STOP=1 -d "$DB" <<'SQL'
DO $$
DECLARE r text;
BEGIN
  FOREACH r IN ARRAY ARRAY['anon','authenticated','service_role','authenticator','sportreel_app'] LOOP
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = r) THEN EXECUTE format('CREATE ROLE %I', r); END IF;
  END LOOP;
END $$;
CREATE SCHEMA auth;
CREATE TABLE auth.users (id uuid PRIMARY KEY DEFAULT gen_random_uuid(), email text);
CREATE FUNCTION auth.uid() RETURNS uuid LANGUAGE sql AS 'SELECT NULL::uuid';
CREATE FUNCTION auth.role() RETURNS text LANGUAGE sql AS 'SELECT NULL::text';
CREATE SCHEMA storage;
CREATE TABLE storage.buckets (id text PRIMARY KEY, name text, public boolean, file_size_limit bigint, allowed_mime_types text[]);
CREATE TABLE storage.objects (id uuid DEFAULT gen_random_uuid(), bucket_id text, name text);
CREATE SCHEMA extensions;
SQL

cd "$ROOT/supabase/migrations"
# File dates do not fully encode dependencies: the core schema and the uploads table come first.
FIRST="20260612_create_core_schema.sql"
LATE="20260723_single_put_size_evidence.sql"
# Hosted-Supabase / Ground Truth hardening that has nothing to act on in this database.
SKIP="20260925_security_advisor_hardening.sql 20261114_security_hardening.sql"
APPLIED_LATE=0
apply() { psql -q -1 -v ON_ERROR_STOP=1 -d "$DB" -f "$1" >/dev/null || { echo "Migration failed: $1" >&2; exit 1; }; }
apply "$FIRST"
for f in *.sql; do
  case " $FIRST $LATE $SKIP " in *" $f "*) continue ;; esac
  apply "$f"
  if [ "$f" = "20260723_source_upload_multipart_foundation.sql" ]; then apply "$LATE"; APPLIED_LATE=1; fi
done
[ "$APPLIED_LATE" = 1 ] || apply "$LATE"
echo "Database $DB is ready"
