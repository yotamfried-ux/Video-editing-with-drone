#!/usr/bin/env python3
"""Apply tracked SportReel production migrations with an exact checksum ledger.

The repository predates a clean migration history, and several legacy files
share date-only prefixes. This runner applies an explicit full-filename sequence, records
SHA-256 after each successful file, and fails on drift instead of guessing remote history.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
import urllib.parse
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
MIGRATIONS = [
    "20260716_add_draft_feedback.sql",
    "20260721_remove_face_recognition.sql",
    "20260723_source_upload_exact_dedup.sql",
    "20260723_source_upload_multipart_foundation.sql",
    "20260723_single_put_size_evidence.sql",
    "20260723_source_upload_local_cleanup_evidence.sql",
    "20260723_upload_batch_verified_gate.sql",
    "20260723_upload_start_idempotency.sql",
    "20260918_api_rate_limit.sql",
    "20260918_remove_residual_biometric_functions.sql",
    "20261218000000_sportreel_app_users.sql",
    "20261222000000_sportreel_user_links.sql",
    "20261222010000_pricing_agorot.sql",
    "20270101000000_app_role_access.sql",
]
# Checksums recorded before comments (and one file name) were edited. The statements are identical, so a database
# that recorded one of these has the migration.
PREVIOUS_CHECKSUMS = {
    "20260721_remove_face_recognition.sql": "36607cef695a4d0dd97dea0c87141da014d9befcd009b4095c3386f8bedb21f5",
    "20260918_api_rate_limit.sql": "f212138cc8dd93fe8adabdeebe4445c5d39e2e716d621acad80c7ab2c9bedf72",
    "20261218000000_sportreel_app_users.sql": "ce11368d0430c00926a1d78b6099cdf94b029a78fa3ee1c0d58fa582596b8876",
}
BIOMETRIC_MIGRATIONS = {
    "20260721_remove_face_recognition.sql",
    "20260918_remove_residual_biometric_functions.sql",
}
CONFIRMATION = "REMOVE_BIOMETRICS"

_LIBPQ_QUERY_ENV = {
    "sslmode": "PGSSLMODE",
    "sslcert": "PGSSLCERT",
    "sslkey": "PGSSLKEY",
    "sslrootcert": "PGSSLROOTCERT",
    "sslcrl": "PGSSLCRL",
    "sslcrldir": "PGSSLCRLDIR",
    "channel_binding": "PGCHANNELBINDING",
    "target_session_attrs": "PGTARGETSESSIONATTRS",
    "application_name": "PGAPPNAME",
    "options": "PGOPTIONS",
    "connect_timeout": "PGCONNECT_TIMEOUT",
    "gssencmode": "PGGSSENCMODE",
}


def required(name: str) -> str:
    value = os.getenv(name, "").strip()
    if not value:
        raise RuntimeError(f"{name} is required")
    return value


def libpq_environment(db_url: str) -> dict[str, str]:
    """Translate a PostgreSQL URI into libpq environment variables.

    Passing the credential-bearing URI on the psql command line risks leaking it through
    process listings or CalledProcessError text. PGDATABASE cannot be relied on to interpret
    a full URI consistently across runner/libpq combinations, so populate the individual
    libpq variables instead.
    """
    parsed = urllib.parse.urlsplit(db_url)
    if parsed.scheme not in {"postgres", "postgresql"}:
        raise RuntimeError("DATABASE_URL must use the postgres:// or postgresql:// scheme")

    try:
        host = parsed.hostname or ""
        port = parsed.port or 5432
    except ValueError:
        raise RuntimeError("DATABASE_URL contains an invalid host or port") from None

    user = urllib.parse.unquote(parsed.username or "")
    password = urllib.parse.unquote(parsed.password or "")
    database = urllib.parse.unquote(parsed.path.lstrip("/"))

    if not host or not user or not password or not database:
        raise RuntimeError(
            "DATABASE_URL must include host, user, password, and database name"
        )

    environment = {key: value for key, value in os.environ.items() if key != "DATABASE_URL"}
    environment.update(
        {
            "PGHOST": host,
            "PGPORT": str(port),
            "PGUSER": user,
            "PGPASSWORD": password,
            "PGDATABASE": database,
            "PGCONNECT_TIMEOUT": os.getenv("PGCONNECT_TIMEOUT", "15"),
        }
    )

    for key, value in urllib.parse.parse_qsl(parsed.query, keep_blank_values=True):
        env_name = _LIBPQ_QUERY_ENV.get(key)
        if env_name and value:
            environment[env_name] = value

    return environment


def psql(db_url: str, *args: str, capture: bool = False) -> str:
    completed = subprocess.run(
        ["psql", "-v", "ON_ERROR_STOP=1", *args],
        check=True,
        text=True,
        stdout=subprocess.PIPE if capture else None,
        stderr=subprocess.PIPE if capture else None,
        env=libpq_environment(db_url),
    )
    return (completed.stdout or "").strip()


def query(db_url: str, sql: str) -> str:
    return psql(db_url, "-At", "-c", sql, capture=True)


def sql_literal(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


LEDGER_SQL = """
        create table if not exists public.sportreel_release_migrations (
          filename text primary key,
          content_sha256 text not null check (content_sha256 ~ '^[0-9a-f]{64}$'),
          applied_at timestamptz not null default now(),
          applied_by_commit text not null
        );
        alter table public.sportreel_release_migrations enable row level security;
        revoke all on table public.sportreel_release_migrations from public;
        """


def ensure_ledger(db_url: str) -> None:
    # The application's database user may read the ledger without owning it, and altering it would then fail.
    if query(db_url, "select to_regclass('public.sportreel_release_migrations') is null;") == "t":
        psql(db_url, "-c", LEDGER_SQL)


def may_migrate(db_url: str) -> bool:
    return query(
        db_url,
        "select pg_has_role(current_user, relowner, 'USAGE') from pg_class "
        "where oid = 'public.sportreel_release_migrations'::regclass;",
    ) == "t"


def owner_sql(filenames: list[str], commit: str, reader: str = "sportreel_app") -> str:
    """One transaction for the owner of the tables: the migrations, their ledger rows, and read access to the ledger."""
    parts = ["begin;", LEDGER_SQL]
    for filename in filenames:
        path = ROOT / "database" / "migrations" / filename
        text = path.read_text(encoding="utf-8")
        if any(line.strip().lower() == "begin;" for line in text.splitlines()):
            raise RuntimeError(f"{filename} opens its own transaction and must be applied separately")
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        known = ", ".join(sql_literal(value) for value in (digest, PREVIOUS_CHECKSUMS.get(filename)) if value)
        parts += [
            f"do $check$ begin if exists (select 1 from public.sportreel_release_migrations where filename = "
            f"{sql_literal(filename)} and content_sha256 not in ({known})) then "
            f"raise exception 'Migration checksum drift for {filename}'; end if; end $check$;",
            text,
            record_sql(filename, digest, commit),
        ]
    parts += [
        f"do $grant$ begin if exists (select 1 from pg_roles where rolname = {sql_literal(reader)}) then "
        f'grant select on public.sportreel_release_migrations to "{reader}"; '
        "drop policy if exists release_migrations_read on public.sportreel_release_migrations; "
        f'create policy release_migrations_read on public.sportreel_release_migrations for select to "{reader}" using (true); '
        "end if; end $grant$;",
        "commit;",
    ]
    return "\n".join(parts) + "\n"


def applied_under_previous_checksum(db_url: str, filename: str) -> bool:
    previous = PREVIOUS_CHECKSUMS.get(filename)
    return bool(previous) and query(
        db_url,
        "select count(*) from public.sportreel_release_migrations "
        f"where content_sha256 = {sql_literal(previous)};",
    ) != "0"


def migration_state(db_url: str, filename: str) -> str | None:
    result = query(
        db_url,
        "select content_sha256 from public.sportreel_release_migrations "
        f"where filename = {sql_literal(filename)};",
    )
    return result or None


def record_sql(filename: str, digest: str, commit: str) -> str:
    return (
        "insert into public.sportreel_release_migrations(filename, content_sha256, applied_by_commit) "
        f"values ({sql_literal(filename)}, {sql_literal(digest)}, {sql_literal(commit)}) "
        "on conflict (filename) do update set "
        "content_sha256 = excluded.content_sha256, "
        "applied_at = now(), applied_by_commit = excluded.applied_by_commit;"
    )


def record_migration(db_url: str, filename: str, digest: str, commit: str) -> None:
    psql(db_url, "-c", record_sql(filename, digest, commit))


def write_evidence(path: Path, evidence: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(evidence, indent=2, sort_keys=True), encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--check-only", action="store_true")
    parser.add_argument(
        "--since",
        default="",
        help="Only consider migrations whose file name sorts at or after this value, for a database whose earlier "
             "schema was imported rather than migrated",
    )
    parser.add_argument(
        "--evidence",
        default=os.getenv("MIGRATION_EVIDENCE_PATH", "/tmp/upload-migration-evidence.json"),
    )
    parser.add_argument(
        "--write-owner-sql",
        metavar="FILE",
        help="Connect to nothing: write the selected migrations as one SQL file for the owner of the tables to run",
    )
    args = parser.parse_args()

    if args.write_owner_sql:
        selected = [filename for filename in MIGRATIONS if filename >= args.since and filename not in BIOMETRIC_MIGRATIONS]
        Path(args.write_owner_sql).write_text(owner_sql(selected, os.getenv("GITHUB_SHA", "owner")), encoding="utf-8")
        print(f"Wrote {len(selected)} migrations to {args.write_owner_sql}")
        return 0

    evidence_path = Path(args.evidence)
    commit = os.getenv("GITHUB_SHA", "local").strip() or "local"
    evidence: dict[str, Any] = {
        "protocol": "sportreel_release_migrations_v1",
        "commit": commit,
        "check_only": args.check_only,
        "migrations": [],
        "secret_values_recorded": False,
        "result": "pending",
    }

    try:
        db_url = required("DATABASE_URL")
        confirmation = os.getenv("CONFIRM_BIOMETRIC_REMOVAL", "").strip()
        ensure_ledger(db_url)

        selected = [filename for filename in MIGRATIONS if filename >= args.since]
        if not selected:
            raise RuntimeError(f"No tracked migration at or after {args.since}")
        for filename in selected:
            path = ROOT / "database" / "migrations" / filename
            if not path.is_file():
                raise RuntimeError(f"Tracked migration is missing: {filename}")
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
            recorded = migration_state(db_url, filename)
            item: dict[str, Any] = {"filename": filename, "content_sha256": digest}

            # Same statements under an older checksum: applied. Only the owner of the ledger can also record the new one.
            if recorded and recorded == PREVIOUS_CHECKSUMS.get(filename) and not may_migrate(db_url):
                recorded = digest
            if recorded != digest and may_migrate(db_url) and applied_under_previous_checksum(db_url, filename):
                record_migration(db_url, filename, digest, commit)
                recorded = digest
            if recorded:
                if recorded != digest:
                    raise RuntimeError(f"Migration checksum drift for {filename}")
                item["status"] = "already_applied"
                evidence["migrations"].append(item)
                continue

            if args.check_only:
                raise RuntimeError(f"Migration is not recorded as applied: {filename}")
            if not may_migrate(db_url):
                raise RuntimeError(
                    f"{filename} is not applied, and this database user does not own the tables. "
                    "The owner applies it once: docs/infrastructure/DEPLOY.md, Database migrations"
                )
            if filename in BIOMETRIC_MIGRATIONS and confirmation != CONFIRMATION:
                raise RuntimeError(
                    "Biometric-removal migration is pending; set "
                    f"CONFIRM_BIOMETRIC_REMOVAL={CONFIRMATION} after explicit approval"
                )

            # A file that opens its own transaction must not run inside another one.
            own_transaction = any(line.strip().lower() == "begin;" for line in path.read_text(encoding="utf-8").splitlines())
            psql(db_url, *([] if own_transaction else ["--single-transaction"]), "-f", str(path))
            record_migration(db_url, filename, digest, commit)
            if migration_state(db_url, filename) != digest:
                raise RuntimeError(f"Migration ledger verification failed for {filename}")
            item["status"] = "applied"
            evidence["migrations"].append(item)

        evidence["result"] = "success"
        write_evidence(evidence_path, evidence)
        print(f"Migration release gate passed for {len(selected)} tracked files")
        return 0
    except Exception as error:
        evidence.update(
            {
                "result": "failure",
                "error_type": type(error).__name__,
                "error": str(error),
            }
        )
        write_evidence(evidence_path, evidence)
        raise


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as error:
        print(f"ERROR: {type(error).__name__}: {error}", file=sys.stderr)
        raise SystemExit(1)
