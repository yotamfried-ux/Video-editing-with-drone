"""Cloud SQL PostgreSQL (psycopg) client with PostgREST-compatible interface."""
from __future__ import annotations

import os
import re
from dataclasses import dataclass
from typing import Any

try:
    import psycopg
    from psycopg.rows import dict_row
except ImportError:  # pragma: no cover - installed via requirements.txt
    psycopg = None  # type: ignore[assignment]
    dict_row = None  # type: ignore[assignment]


def _require_psycopg():
    if psycopg is None:
        raise RuntimeError("psycopg is required for Cloud SQL access (pip install 'psycopg[binary]>=3.2.0').")
    return psycopg, dict_row

_IDENT_RE = re.compile(r"^[a-zA-Z_][a-zA-Z0-9_]*$")


def _quote_ident(name: str) -> str:
    if not _IDENT_RE.match(name):
        raise ValueError(f"Invalid SQL identifier: {name}")
    return f'"{name}"'


def _quote_col(col: str) -> str:
    col = col.strip()
    if col == "*":
        return "*"
    return ".".join("*" if p == "*" else _quote_ident(p) for p in col.split("."))


def get_database_url() -> str:
    url = (os.environ.get("DATABASE_URL") or os.environ.get("CLOUD_SQL_DATABASE_URL") or "").strip()
    if not url:
        raise RuntimeError(
            "DATABASE_URL (or CLOUD_SQL_DATABASE_URL) is not configured for Cloud SQL (sportreel_db)."
        )
    return url


@dataclass
class PgResponse:
    data: Any
    count: int | None = None


class _NotMigratedBucket:
    def __init__(self, bucket: str) -> None:
        self._bucket = bucket

    def __getattr__(self, name: str):
        def _fail(*_args: Any, **_kwargs: Any) -> Any:
            raise RuntimeError(
                f"NOT_MIGRATED: storage.from_({self._bucket!r}).{name} requires STORAGE_DECISION "
                "(SportReel uses Cloudflare R2; legacy Supabase Storage bucket APIs are removed)."
            )

        return _fail


class _NotMigratedStorage:
    def from_(self, bucket: str) -> _NotMigratedBucket:
        return _NotMigratedBucket(bucket)

    def __getattr__(self, name: str):
        def _fail(*_args: Any, **_kwargs: Any) -> Any:
            raise RuntimeError(
                f"NOT_MIGRATED: storage.{name} requires STORAGE_DECISION."
            )

        return _fail


class _NotMigratedAuth:
    def __getattr__(self, name: str):
        def _fail(*_args: Any, **_kwargs: Any) -> Any:
            raise RuntimeError(
                f"NOT_MIGRATED: auth.{name} requires AUTH_DECISION."
            )

        return _fail


def _parse_select(columns: str | None) -> str:
    if not columns or columns.strip() in ("", "*"):
        return "*"
    parts = [p.strip() for p in columns.split(",") if p.strip() and "(" not in p and ")" not in p]
    if not parts:
        return "*"
    return ", ".join(_quote_col(p) for p in parts)


class _PgQueryBuilder:
    def __init__(self, dsn: str, table: str, schema: str = "public") -> None:
        self._dsn = dsn
        self._schema = schema
        self._table = table
        self._action = "select"
        self._select_cols = "*"
        self._payload: Any = None
        self._on_conflict: str | None = None
        self._ignore_duplicates = False
        self._want_count = False
        self._head_only = False
        self._filters: list[tuple[str, str, Any]] = []
        self._orders: list[str] = []
        self._limit_val: int | None = None
        self._offset_val: int | None = None
        self._mode = "many"

    @property
    def _qualified(self) -> str:
        if "." in self._table:
            s, t = self._table.split(".", 1)
            return f"{_quote_ident(s)}.{_quote_ident(t)}"
        return f"{_quote_ident(self._schema)}.{_quote_ident(self._table)}"

    def select(self, columns: str = "*", count: str | None = None, head: bool = False) -> "_PgQueryBuilder":
        self._select_cols = _parse_select(columns)
        if count:
            self._want_count = True
        if head:
            self._head_only = True
        return self

    def insert(self, data: dict[str, Any] | list[dict[str, Any]]) -> "_PgQueryBuilder":
        self._action = "insert"
        self._payload = data
        return self

    def update(self, data: dict[str, Any]) -> "_PgQueryBuilder":
        self._action = "update"
        self._payload = data
        return self

    def upsert(
        self,
        data: dict[str, Any] | list[dict[str, Any]],
        on_conflict: str | None = None,
        ignore_duplicates: bool = False,
    ) -> "_PgQueryBuilder":
        self._action = "upsert"
        self._payload = data
        self._on_conflict = on_conflict
        self._ignore_duplicates = ignore_duplicates
        return self

    def delete(self) -> "_PgQueryBuilder":
        self._action = "delete"
        return self

    def eq(self, col: str, val: Any) -> "_PgQueryBuilder":
        self._filters.append(("eq", col, val))
        return self

    def neq(self, col: str, val: Any) -> "_PgQueryBuilder":
        self._filters.append(("neq", col, val))
        return self

    def gt(self, col: str, val: Any) -> "_PgQueryBuilder":
        self._filters.append(("gt", col, val))
        return self

    def gte(self, col: str, val: Any) -> "_PgQueryBuilder":
        self._filters.append(("gte", col, val))
        return self

    def lt(self, col: str, val: Any) -> "_PgQueryBuilder":
        self._filters.append(("lt", col, val))
        return self

    def lte(self, col: str, val: Any) -> "_PgQueryBuilder":
        self._filters.append(("lte", col, val))
        return self

    def ilike(self, col: str, pattern: str) -> "_PgQueryBuilder":
        self._filters.append(("ilike", col, pattern))
        return self

    def is_(self, col: str, val: Any) -> "_PgQueryBuilder":
        self._filters.append(("is", col, val))
        return self

    def in_(self, col: str, vals: list[Any] | tuple[Any, ...]) -> "_PgQueryBuilder":
        self._filters.append(("in", col, list(vals)))
        return self

    def not_(self, col: str, op: str, val: Any) -> "_PgQueryBuilder":
        self._filters.append(("not", col, (op, val)))
        return self

    def order(self, col: str, desc: bool = False, nullsfirst: bool | None = None) -> "_PgQueryBuilder":
        direction = "DESC" if desc else "ASC"
        nulls = ""
        if nullsfirst is True:
            nulls = " NULLS FIRST"
        elif nullsfirst is False:
            nulls = " NULLS LAST"
        self._orders.append(f"{_quote_col(col)} {direction}{nulls}")
        return self

    def limit(self, count: int) -> "_PgQueryBuilder":
        self._limit_val = int(count)
        return self

    def range(self, start: int, end: int) -> "_PgQueryBuilder":
        self._offset_val = max(0, int(start))
        self._limit_val = max(0, int(end) - int(start) + 1)
        return self

    def single(self) -> "_PgQueryBuilder":
        self._mode = "single"
        return self

    def maybe_single(self) -> "_PgQueryBuilder":
        self._mode = "maybe_single"
        return self

    def _build_where(self, params: list[Any]) -> str:
        if not self._filters:
            return ""
        clauses: list[str] = []
        for op, col, val in self._filters:
            qcol = _quote_col(col)
            if op == "eq":
                params.append(val)
                clauses.append(f"{qcol} = %s")
            elif op == "neq":
                params.append(val)
                clauses.append(f"{qcol} <> %s")
            elif op == "gt":
                params.append(val)
                clauses.append(f"{qcol} > %s")
            elif op == "gte":
                params.append(val)
                clauses.append(f"{qcol} >= %s")
            elif op == "lt":
                params.append(val)
                clauses.append(f"{qcol} < %s")
            elif op == "lte":
                params.append(val)
                clauses.append(f"{qcol} <= %s")
            elif op == "ilike":
                params.append(val)
                clauses.append(f"{qcol} ILIKE %s")
            elif op == "is":
                if val is None or str(val).lower() == "null":
                    clauses.append(f"{qcol} IS NULL")
                elif val is True or str(val).lower() == "true":
                    clauses.append(f"{qcol} IS TRUE")
                elif val is False or str(val).lower() == "false":
                    clauses.append(f"{qcol} IS FALSE")
                else:
                    params.append(val)
                    clauses.append(f"{qcol} IS NOT DISTINCT FROM %s")
            elif op == "in":
                if not val:
                    clauses.append("FALSE")
                else:
                    placeholders = ", ".join(["%s"] * len(val))
                    params.extend(val)
                    clauses.append(f"{qcol} IN ({placeholders})")
            elif op == "not":
                sub_op, sub_val = val
                if sub_op == "is" and (sub_val is None or str(sub_val).lower() == "null"):
                    clauses.append(f"{qcol} IS NOT NULL")
                else:
                    params.append(sub_val)
                    clauses.append(f"NOT ({qcol} = %s)")
        return " WHERE " + " AND ".join(clauses)

    def execute(self) -> PgResponse:
        params: list[Any] = []
        count: int | None = None
        pg, row_fac = _require_psycopg()
        with pg.connect(self._dsn, row_factory=row_fac, autocommit=True) as conn:
            with conn.cursor() as cur:
                if self._action == "select":
                    where_sql = self._build_where(params)
                    if self._want_count:
                        cur.execute(f"SELECT COUNT(*) AS c FROM {self._qualified}{where_sql}", params)
                        row = cur.fetchone()
                        count = int(row["c"]) if row else 0
                        if self._head_only:
                            return PgResponse(data=None, count=count)
                    sql = f"SELECT {self._select_cols} FROM {self._qualified}{where_sql}"
                    if self._orders:
                        sql += " ORDER BY " + ", ".join(self._orders)
                    if self._limit_val is not None:
                        sql += f" LIMIT {self._limit_val}"
                    if self._offset_val is not None:
                        sql += f" OFFSET {self._offset_val}"
                    cur.execute(sql, params)
                    rows = cur.fetchall()
                elif self._action in ("insert", "upsert"):
                    items = self._payload if isinstance(self._payload, list) else [self._payload]
                    if not items:
                        return PgResponse(data=[])
                    cols = list(dict.fromkeys(k for item in items for k in item.keys()))
                    col_list = ", ".join(_quote_ident(c) for c in cols)
                    tuples: list[str] = []
                    for item in items:
                        vals_sql: list[str] = []
                        for c in cols:
                            if c not in item:
                                vals_sql.append("DEFAULT")
                            else:
                                params.append(item[c])
                                vals_sql.append("%s")
                        tuples.append("(" + ", ".join(vals_sql) + ")")
                    sql = f"INSERT INTO {self._qualified} ({col_list}) VALUES {', '.join(tuples)}"
                    if self._action == "upsert":
                        conflict_cols = ", ".join(
                            _quote_ident(c.strip())
                            for c in (self._on_conflict or "id").split(",")
                            if c.strip()
                        )
                        if self._ignore_duplicates:
                            sql += f" ON CONFLICT ({conflict_cols}) DO NOTHING"
                        else:
                            set_clause = ", ".join(
                                f"{_quote_ident(c)} = EXCLUDED.{_quote_ident(c)}" for c in cols
                            )
                            sql += f" ON CONFLICT ({conflict_cols}) DO UPDATE SET {set_clause}"
                    sql += f" RETURNING {self._select_cols}"
                    cur.execute(sql, params)
                    rows = cur.fetchall()
                elif self._action == "update":
                    entries = list((self._payload or {}).items())
                    if not entries:
                        return PgResponse(data=[])
                    set_parts: list[str] = []
                    for k, v in entries:
                        params.append(v)
                        set_parts.append(f"{_quote_ident(k)} = %s")
                    where_sql = self._build_where(params)
                    sql = f"UPDATE {self._qualified} SET {', '.join(set_parts)}{where_sql} RETURNING {self._select_cols}"
                    cur.execute(sql, params)
                    rows = cur.fetchall()
                elif self._action == "delete":
                    where_sql = self._build_where(params)
                    sql = f"DELETE FROM {self._qualified}{where_sql} RETURNING {self._select_cols}"
                    cur.execute(sql, params)
                    rows = cur.fetchall()
                else:
                    raise ValueError(f"Unsupported action: {self._action}")

        if self._mode == "single":
            if not rows:
                raise RuntimeError("No rows returned for .single()")
            return PgResponse(data=rows[0], count=count)
        if self._mode == "maybe_single":
            return PgResponse(data=rows[0] if rows else None, count=count)
        return PgResponse(data=rows, count=count)


class _PgRpcBuilder:
    def __init__(self, dsn: str, fn: str, params: dict[str, Any] | None = None, schema: str = "public") -> None:
        self._dsn = dsn
        self._fn = fn
        self._params = params or {}
        self._schema = schema

    def execute(self) -> PgResponse:
        values: list[Any] = []
        named: list[str] = []
        for k, v in self._params.items():
            values.append(v)
            named.append(f"{_quote_ident(k)} => %s")
        sql = f"SELECT * FROM {_quote_ident(self._schema)}.{_quote_ident(self._fn)}({', '.join(named)})"
        pg, row_fac = _require_psycopg()
        with pg.connect(self._dsn, row_factory=row_fac, autocommit=True) as conn:
            with conn.cursor() as cur:
                cur.execute(sql, values)
                rows = cur.fetchall()
        if len(rows) == 1 and len(rows[0]) == 1 and self._fn in rows[0]:
            return PgResponse(data=rows[0][self._fn])
        return PgResponse(data=rows)


class PgClient:
    """psycopg-backed PostgreSQL client matching the PostgREST client surface."""

    def __init__(self, dsn: str | None = None, schema: str = "public") -> None:
        self._dsn = dsn or get_database_url()
        self._schema = schema
        self.auth = _NotMigratedAuth()
        self.storage = _NotMigratedStorage()

    def table(self, name: str) -> _PgQueryBuilder:
        return _PgQueryBuilder(self._dsn, name, self._schema)

    def from_(self, name: str) -> _PgQueryBuilder:
        return self.table(name)

    def rpc(self, fn: str, params: dict[str, Any] | None = None) -> _PgRpcBuilder:
        return _PgRpcBuilder(self._dsn, fn, params, self._schema)

    def ping(self) -> bool:
        pg, _ = _require_psycopg()
        with pg.connect(self._dsn, autocommit=True) as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT 1")
                row = cur.fetchone()
                return bool(row and row[0] == 1)


Client = PgClient


def create_pg_client(*_args: Any, dsn: str | None = None, **_kwargs: Any) -> PgClient:
    """Create a Cloud SQL PostgreSQL client. Ignores legacy (url, key) positional args."""
    return PgClient(dsn=dsn)
