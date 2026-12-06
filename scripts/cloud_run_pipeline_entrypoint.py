#!/usr/bin/env python3
"""Cloud Run Job entrypoint for SportReel pipeline.

Bridges existing REST-style DB calls (SUPABASE_URL/rest/v1/<table>) to Cloud SQL
(`CLOUD_SQL_DATABASE_URL` / `sportreel_db`) via a local in-process PostgREST shim,
derives R2_ENDPOINT_URL from R2_ACCOUNT_ID if unset, and runs `smoke`, `run`, or
`qualify` mode.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlencode, urlparse, urlunparse

SAFE_IDENT = re.compile(r"^[a-zA-Z_][a-zA-Z0-9_]*$")
PRISMA_ONLY_PARAMS = {"connection_limit", "pool_timeout", "schema", "pgbouncer"}


def _sanitize_pg_url(url: str) -> str:
    if not url:
        return url
    u = urlparse(url)
    qs = parse_qs(u.query, keep_blank_values=True)
    clean_qs = {k: v for k, v in qs.items() if k not in PRISMA_ONLY_PARAMS}
    return urlunparse(u._replace(query=urlencode(clean_qs, doseq=True)))


def _build_where(params: dict[str, list[str]]):
    clauses, vals = [], []
    for k, vs in params.items():
        if k in ("select", "order", "limit", "offset", "on_conflict"):
            continue
        if not SAFE_IDENT.match(k):
            continue
        for raw in vs:
            if raw.startswith("eq."):
                clauses.append(f'"{k}" = %s')
                vals.append(raw[3:])
            elif raw.startswith("neq."):
                clauses.append(f'"{k}" <> %s')
                vals.append(raw[4:])
            elif raw.startswith("is."):
                v = raw[3:].lower()
                if v == "null":
                    clauses.append(f'"{k}" IS NULL')
                elif v in ("true", "false"):
                    clauses.append(f'"{k}" IS {v.upper()}')
            elif raw.startswith("not.is."):
                if raw[7:].lower() == "null":
                    clauses.append(f'"{k}" IS NOT NULL')
            elif raw.startswith("in.(") and raw.endswith(")"):
                items = [x.strip().strip('"').strip("'") for x in raw[4:-1].split(",") if x.strip()]
                if items:
                    ph = ", ".join(["%s"] * len(items))
                    clauses.append(f'"{k}" IN ({ph})')
                    vals.extend(items)
    sql = (" WHERE " + " AND ".join(clauses)) if clauses else ""
    return sql, vals


def start_postgrest_shim(db_url: str, port: int = 54321) -> ThreadingHTTPServer:
    import psycopg
    from psycopg.rows import dict_row

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):
            pass

        def _send(self, code: int, body: object):
            raw = json.dumps(body, default=str).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def _parse(self):
            u = urlparse(self.path)
            parts = [p for p in u.path.split("/") if p]
            # Expect /rest/v1/<table>
            table = parts[-1] if len(parts) >= 3 and parts[0] == "rest" else ""
            if not SAFE_IDENT.match(table):
                return None, None
            return table, parse_qs(u.query)

        def do_GET(self):
            table, qs = self._parse()
            if not table:
                return self._send(404, {"error": "invalid_table"})
            cols = "*"
            if "select" in qs and qs["select"][0] not in ("*", ""):
                req_cols = [c.strip() for c in qs["select"][0].split(",") if SAFE_IDENT.match(c.strip())]
                if req_cols:
                    cols = ", ".join(f'"{c}"' for c in req_cols)
            where_sql, vals = _build_where(qs)
            order_sql = ""
            if "order" in qs:
                o = qs["order"][0].split(".")
                if SAFE_IDENT.match(o[0]):
                    direction = "DESC" if len(o) > 1 and o[1].lower() == "desc" else "ASC"
                    order_sql = f' ORDER BY "{o[0]}" {direction}'
            limit_sql = ""
            if "limit" in qs and qs["limit"][0].isdigit():
                limit_sql = f" LIMIT {int(qs['limit'][0])}"
            sql = f'SELECT {cols} FROM "{table}"{where_sql}{order_sql}{limit_sql}'
            try:
                with psycopg.connect(db_url, row_factory=dict_row) as conn:
                    rows = conn.execute(sql, vals).fetchall()
                return self._send(200, rows)
            except Exception as exc:
                return self._send(500, {"error": str(exc)})

        def do_POST(self):
            table, qs = self._parse()
            if not table:
                return self._send(404, {"error": "invalid_table"})
            length = int(self.headers.get("Content-Length", "0"))
            payload = json.loads(self.rfile.read(length) or b"{}")
            rows_in = payload if isinstance(payload, list) else [payload]
            if not rows_in:
                return self._send(200, [])
            cols = [c for c in rows_in[0].keys() if SAFE_IDENT.match(c)]
            col_sql = ", ".join(f'"{c}"' for c in cols)
            ph = ", ".join(["%s"] * len(cols))
            sql = f'INSERT INTO "{table}" ({col_sql}) VALUES ({ph}) RETURNING *'
            out = []
            try:
                with psycopg.connect(db_url, row_factory=dict_row) as conn:
                    for r in rows_in:
                        vals = [json.dumps(r[c]) if isinstance(r[c], (dict, list)) else r.get(c) for c in cols]
                        out.extend(conn.execute(sql, vals).fetchall())
                    conn.commit()
                return self._send(201, out)
            except Exception as exc:
                return self._send(500, {"error": str(exc)})

        def do_PATCH(self):
            table, qs = self._parse()
            if not table:
                return self._send(404, {"error": "invalid_table"})
            length = int(self.headers.get("Content-Length", "0"))
            payload = json.loads(self.rfile.read(length) or b"{}")
            cols = [c for c in payload.keys() if SAFE_IDENT.match(c)]
            if not cols:
                return self._send(400, {"error": "empty_patch"})
            set_sql = ", ".join(f'"{c}" = %s' for c in cols)
            set_vals = [json.dumps(payload[c]) if isinstance(payload[c], (dict, list)) else payload[c] for c in cols]
            where_sql, w_vals = _build_where(qs)
            sql = f'UPDATE "{table}" SET {set_sql}{where_sql} RETURNING *'
            try:
                with psycopg.connect(db_url, row_factory=dict_row) as conn:
                    rows = conn.execute(sql, set_vals + w_vals).fetchall()
                    conn.commit()
                return self._send(200, rows)
            except Exception as exc:
                return self._send(500, {"error": str(exc)})

    srv = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    return srv


def run_cmd(cmd: list[str], check: bool = True) -> int:
    print(f"[entrypoint] $ {' '.join(cmd)}", flush=True)
    res = subprocess.run(cmd)
    if check and res.returncode != 0:
        raise SystemExit(res.returncode)
    return res.returncode


def main() -> int:
    mode = os.getenv("PIPELINE_MODE", "run").strip().lower()
    db_url = _sanitize_pg_url(os.getenv("CLOUD_SQL_DATABASE_URL", "").strip())
    if db_url:
        start_postgrest_shim(db_url, 54321)
        os.environ["SUPABASE_URL"] = "http://127.0.0.1:54321"
        os.environ.setdefault("SUPABASE_SERVICE_KEY", "cloud-sql-local")
        print("[entrypoint] Started Cloud SQL PostgREST shim on http://127.0.0.1:54321", flush=True)

    acct = os.getenv("R2_ACCOUNT_ID", "").strip()
    if acct and not os.getenv("R2_ENDPOINT_URL"):
        os.environ["R2_ENDPOINT_URL"] = f"https://{acct}.r2.cloudflarestorage.com"

    if mode == "smoke":
        run_cmd(["ffmpeg", "-version"])
        run_cmd([sys.executable, "-c", "import torch, ultralytics, openvino, psycopg, boto3; print('IMPORTS_OK')"])
        run_cmd([sys.executable, "scripts/preflight_yolo_weights.py"])
        if db_url:
            import psycopg
            with psycopg.connect(db_url) as conn:
                cnt = conn.execute("SELECT COUNT(*) FROM information_schema.tables WHERE table_schema='public'").fetchone()[0]
                print(f"[entrypoint] Cloud SQL sportreel_db connected OK (public tables={cnt})", flush=True)
        if os.getenv("R2_BUCKET"):
            run_cmd([sys.executable, "scripts/check_storage_access.py"])
        print("[entrypoint] SMOKE_OK", flush=True)
        return 0

    run_id = os.getenv("TRACKED_RUN_ID", "").strip()
    if mode == "qualify":
        run_cmd([sys.executable, "scripts/preflight_yolo_weights.py"])
        run_cmd([sys.executable, "scripts/check_storage_access.py"])
        run_cmd([sys.executable, "scripts/assert_cold_inference.py", "--prepare"])
        return run_cmd(["bash", "scripts/run_pipeline_with_diagnostics.sh"])

    # Default: production/staging run mode
    run_cmd([sys.executable, "scripts/preflight_yolo_weights.py"])
    run_cmd([sys.executable, "scripts/check_storage_access.py"])
    if run_id:
        run_cmd([sys.executable, "scripts/export_pipeline_input_manifest.py", run_id])
    run_cmd([sys.executable, "scripts/preflight_frozen_inputs.py", "--phase", "run"])
    run_cmd([sys.executable, "scripts/assert_cold_inference.py", "--prepare"])
    rc = run_cmd(["bash", "scripts/run_pipeline_with_diagnostics.sh"], check=False)
    if run_id:
        run_cmd([sys.executable, "scripts/finalize_unfinished_run.py", "--table", "pipeline_runs"], check=False)
        run_cmd([sys.executable, "scripts/finalize_upload_batch.py", "--run-id", run_id], check=False)
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
