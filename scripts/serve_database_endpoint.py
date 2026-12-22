#!/usr/bin/env python3
"""CI side of the database connection: serve the local REST endpoint over a running Cloud SQL proxy.

Reads the connection string from SOURCE_DATABASE_URL, points it at the proxy, checks that the database answers and
only then writes DATABASE_URL, DB_REST_URL and DB_REST_KEY to the GitHub environment file. Keeps running afterwards.
"""
from __future__ import annotations

import argparse
import os
import secrets
import sys
import threading
import time
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, unquote, urlsplit, urlunsplit

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

# `host` names the Cloud SQL socket, and TLS ends at the proxy; the others are Prisma's own parameters.
DROPPED_PARAMS = {"host", "sslmode", "connection_limit", "pool_timeout", "schema", "pgbouncer"}


def through_proxy(url: str, port: int) -> str:
    parts = urlsplit(url)
    if parts.scheme not in ("postgres", "postgresql") or "@" not in parts.netloc or not parts.path.strip("/"):
        raise SystemExit("SOURCE_DATABASE_URL must be a PostgreSQL URL with a user and a database name")
    query = urlencode([(k, v) for k, v in parse_qsl(parts.query) if k not in DROPPED_PARAMS])
    return urlunsplit(("postgresql", f"{parts.netloc.rsplit('@', 1)[0]}@127.0.0.1:{port}", parts.path, query, ""))


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--proxy-port", type=int, required=True)
    parser.add_argument("--port", type=int, default=0)
    parser.add_argument("--github-env", required=True)
    parser.add_argument("--check-seconds", type=int, default=25)
    args = parser.parse_args()

    from integrations import postgrest_shim
    from integrations.pg_client import PgClient

    url = through_proxy(os.environ.pop("SOURCE_DATABASE_URL", ""), args.proxy_port)
    deadline = time.monotonic() + args.check_seconds
    while True:
        try:
            PgClient(dsn=url).ping()
            break
        except Exception as exc:  # noqa: BLE001 - the proxy may still be starting
            if time.monotonic() > deadline:
                print(f"database is not reachable: {type(exc).__name__}", flush=True)
                return 1
            time.sleep(1)

    server = postgrest_shim.start(url, args.port)
    key = secrets.token_hex(16)
    with open(args.github_env, "a", encoding="utf-8") as out:
        out.write(f"DATABASE_URL={url}\nDB_REST_URL=http://127.0.0.1:{server.server_address[1]}\nDB_REST_KEY={key}\n")
    password = urlsplit(url).password or ""
    for secret in {url, password, unquote(password), key} - {""}:
        print(f"::add-mask::{secret}")
    print("READY", flush=True)
    threading.Event().wait()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
