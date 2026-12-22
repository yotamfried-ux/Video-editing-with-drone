"""Local PostgREST-compatible endpoint over Cloud SQL, for the scripts that speak REST.

Covers what the repository uses: GET/POST/PATCH/DELETE on tables, ``Prefer: resolution=merge-duplicates`` and
``/rpc/<function>``. Anything it does not understand is refused with 400. In particular an unknown filter is never
dropped: a PATCH without its guard would change other rows.
"""
from __future__ import annotations

import csv
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qsl, unquote, urlparse

from integrations.pg_client import PgClient, _COMPARISONS

RESERVED = {"select", "order", "limit", "offset", "on_conflict", "columns"}


class UnsupportedRequest(ValueError):
    pass


def _in_values(raw: str) -> list[str]:
    if not (raw.startswith("(") and raw.endswith(")")):
        raise UnsupportedRequest(f"in filter needs a list: {raw!r}")
    inner = raw[1:-1]
    return next(csv.reader([inner], skipinitialspace=True), []) if inner.strip() else []


def _filter(query, column: str, raw: str):
    negate = raw.startswith("not.")
    op, dot, value = (raw[4:] if negate else raw).partition(".")
    if not dot or op not in {*_COMPARISONS, "is", "in"}:
        raise UnsupportedRequest(f"unsupported filter {column}={raw!r}")
    if op in ("like", "ilike"):
        value = value.replace("*", "%")
    operand = _in_values(value) if op == "in" else value
    if negate:
        return query.not_(column, op, operand)
    return getattr(query, {"is": "is_", "in": "in_"}.get(op, op))(column, operand)


def _apply(query, params: list[tuple[str, str]], *, filters_only: bool = False):
    for name, raw in params:
        if name not in RESERVED:
            query = _filter(query, name, raw)
        elif name in ("select", "columns", "on_conflict"):
            continue
        elif filters_only:
            raise UnsupportedRequest(f"{name} is only supported when reading")
        elif name == "order":
            for term in raw.split(","):
                column, *flags = term.split(".")
                if set(flags) - {"asc", "desc", "nullsfirst", "nullslast"}:
                    raise UnsupportedRequest(f"unsupported order {term!r}")
                nulls = True if "nullsfirst" in flags else False if "nullslast" in flags else None
                query = query.order(column, desc="desc" in flags, nullsfirst=nulls)
        elif name == "limit":
            query = query.limit(int(raw))
        elif name == "offset":
            query._offset_val = int(raw)
    return query


def handle(client: PgClient, method: str, path: str, body: object, prefer: str = "") -> tuple[int, object]:
    """Serve one request; returns (status, JSON body)."""
    url = urlparse(path)
    parts = [unquote(part) for part in url.path.split("/") if part]
    if parts[:2] != ["rest", "v1"] or len(parts) not in (3, 4):
        return 404, {"message": f"unknown path {url.path}"}
    params = parse_qsl(url.query, keep_blank_values=True)
    options = dict(params)
    if len(parts) == 4:
        if parts[2] != "rpc" or method != "POST":
            return 404, {"message": f"unknown path {url.path}"}
        return 200, client.rpc(parts[3], body or {}).execute().data

    table = client.table(parts[2])
    if method == "GET":
        return 200, _apply(table.select(options.get("select", "*")), params).execute().data
    if method == "POST":
        if "resolution=" in prefer:
            query = table.upsert(body, on_conflict=options.get("on_conflict"),
                                 ignore_duplicates="resolution=ignore-duplicates" in prefer)
        else:
            query = table.insert(body)
        return 201, query.execute().data
    if method in ("PATCH", "DELETE"):
        query = table.update(body) if method == "PATCH" else table.delete()
        return 200, _apply(query, params, filters_only=True).execute().data
    return 405, {"message": f"unsupported method {method}"}


def start(db_url: str, port: int = 0) -> ThreadingHTTPServer:
    client = PgClient(dsn=db_url)

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):
            pass

        def _serve(self):
            try:
                raw = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                status, body = handle(client, self.command, self.path, json.loads(raw) if raw else None,
                                      self.headers.get("Prefer", ""))
            except ValueError as exc:  # includes UnsupportedRequest and malformed JSON
                status, body = 400, {"message": str(exc)}
            except Exception as exc:  # noqa: BLE001 - reported to the caller like PostgREST does
                code = getattr(exc, "sqlstate", None)
                status, body = (409 if code == "23505" else 400 if code else 500), {"code": code, "message": str(exc)}
            payload = json.dumps(body, default=str).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        do_GET = do_POST = do_PATCH = do_DELETE = _serve

    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server
