#!/usr/bin/env python3
"""Release migrations when the application's database user does not own the tables (first release, run 51266393573).

    PGHOST=127.0.0.1 PGUSER=postgres web-api/scripts/prepare-test-db.sh sportreel_test
    TEST_DATABASE_URL=postgresql://postgres@127.0.0.1:5432/sportreel_test python3 scripts/test_release_migrations_owner.py

The database must be local and disposable (name ending in _test). It is copied, and the copy is dropped.
"""
from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import urllib.parse
from pathlib import Path

import apply_upload_release_migrations as migration

DSN = os.getenv("TEST_DATABASE_URL", "")
if not DSN:
    print("SKIPPED: TEST_DATABASE_URL is not set")
    raise SystemExit(0)
url = urllib.parse.urlsplit(DSN)
source = url.path.lstrip("/")
if url.hostname not in ("127.0.0.1", "localhost") or not source.endswith("_test"):
    raise SystemExit("Refusing: TEST_DATABASE_URL must be a local database whose name ends in _test")
COPY = "release_owner_copy_test"
SINCE = "20261218"


def dsn(user: str, database: str) -> str:
    return f"postgresql://{user}:unused@{url.hostname}:{url.port or 5432}/{database}"


def sql(statement: str, database: str = COPY) -> str:
    return migration.query(dsn(url.username or "postgres", database), statement)


def release(*args: str) -> subprocess.CompletedProcess[str]:
    with tempfile.TemporaryDirectory() as directory:
        return subprocess.run(
            [sys.executable, migration.__file__, "--since", SINCE, "--evidence", str(Path(directory) / "e.json"), *args],
            env={**os.environ, "DATABASE_URL": dsn("sportreel_app", COPY)}, text=True, capture_output=True, check=False)


def main() -> int:
    if sql("select count(*) from pg_roles where rolname = 'sportreel_app'", source) == "0":
        sql("create role sportreel_app", source)
    sql("alter role sportreel_app login", source)
    sql(f"drop database if exists {COPY}", "postgres")
    sql(f"create database {COPY} template {source}", "postgres")
    try:
        # As in production: the owner created a ledger and the tables, the application only reads and writes rows.
        sql("drop table if exists public.sportreel_release_migrations;" + migration.LEDGER_SQL
            + "grant select, insert, update, delete on all tables in schema public to sportreel_app;"
            + "delete from public.pricing; insert into public.pricing (sport, price_ils) values ('surfing', 79);")
        before = release()
        assert before.returncode != 0 and "does not own the tables" in before.stderr, before.stderr
        assert "must be owner" not in before.stderr, before.stderr

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "owner.sql"
            env = {key: value for key, value in os.environ.items() if key != "GITHUB_SHA"}
            subprocess.run([sys.executable, migration.__file__, "--since", SINCE, "--write-owner-sql", str(path)], check=True, env=env)
            stored = migration.ROOT / "database" / "owner" / "first_release.sql"
            assert path.read_text() == stored.read_text(), "regenerate database/owner/first_release.sql (docs/infrastructure/DEPLOY.md)"
            for _ in range(2):  # running it again changes nothing
                migration.psql(dsn(url.username or "postgres", COPY), "-q", "-f", str(path))
                assert sql("select price_ils::int from public.pricing where sport = 'surfing'") == "7900"

        for args in ((), ("--check-only",)):
            after = release(*args)
            assert after.returncode == 0, after.stderr
        assert sql("select pg_get_userbyid(relowner) <> 'sportreel_app' from pg_class "
                   "where oid = 'public.sportreel_release_migrations'::regclass") == "t"

        sql("update public.sportreel_release_migrations set content_sha256 = repeat('0', 64) where filename like '%pricing%'")
        drift = release()
        assert drift.returncode != 0 and "checksum drift" in drift.stderr, drift.stderr
    finally:
        sql(f"drop database if exists {COPY}", "postgres")
    print("PASS: the owner applies migrations once, and a release without ownership verifies them")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
