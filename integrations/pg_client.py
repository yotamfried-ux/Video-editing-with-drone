"""Cloud SQL PostgreSQL (psycopg) client with PostgREST-compatible interface."""
from __future__ import annotations

import datetime as _dt
import json
import os
import re
import sys
import time
import uuid
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

try:
    import psycopg
    from psycopg import sql
    from psycopg.rows import dict_row
except ImportError:  # pragma: no cover - installed via requirements.txt
    psycopg = None  # type: ignore[assignment]
    sql = None  # type: ignore[assignment]
    dict_row = None  # type: ignore[assignment]


def _require_psycopg():
    if psycopg is None:
        raise RuntimeError("psycopg is required for Cloud SQL access (pip install 'psycopg[binary]>=3.2.0').")
    return psycopg, dict_row


# A run makes hundreds of short connections over hours, and one that the database refuses or drops must not end it.
# Only opening is repeated: no statement was sent yet, so nothing can be written twice.
_CONNECT_WAITS_SEC = (1, 2, 4, 8, 15, 30)
_PERMANENT_CONNECT_ERRORS = ("authentication failed", "no password supplied", "does not exist", "permission denied",
                             "not permitted to log in", "could not translate host name")


def _connect(dsn: str, **options: Any):
    pg, _ = _require_psycopg()
    for wait in (*_CONNECT_WAITS_SEC, None):
        try:
            return pg.connect(dsn, **options)
        except pg.OperationalError as exc:
            if wait is None or any(text in str(exc).lower() for text in _PERMANENT_CONNECT_ERRORS):
                raise
            print(f"[database] connection failed, next attempt in {wait} s", file=sys.stderr, flush=True)
            time.sleep(wait)


_IDENT_RE = re.compile(r"[a-zA-Z_][a-zA-Z0-9_]*")


# Statements are composed with psycopg.sql: names become sql.Identifier, values become placeholders, and sql.SQL only
# ever receives text written in this file. A name that is not a plain identifier is refused before that.
def _quote_ident(*names: str) -> sql.Identifier:
    for name in names:
        if not _IDENT_RE.fullmatch(name):
            raise ValueError(f"Invalid SQL identifier: {name}")
    return sql.Identifier(*names)


def _quote_col(col: str) -> sql.Composable:
    parts = col.strip().split(".")
    return sql.SQL(".").join(sql.SQL("*") if p == "*" else _quote_ident(p) for p in parts)


def _comma(parts: Any) -> sql.Composed:
    return sql.SQL(", ").join(parts)


def get_database_url() -> str:
    url = (os.environ.get("DATABASE_URL") or os.environ.get("CLOUD_SQL_DATABASE_URL") or "").strip()
    if not url:
        raise RuntimeError(
            "DATABASE_URL (or CLOUD_SQL_DATABASE_URL) is not configured for Cloud SQL (sportreel_db)."
        )
    return url


def _to_wire(value: Any) -> Any:
    """Return what the PostgREST API returned: callers compare ids as text and serialize rows to JSON."""
    if isinstance(value, uuid.UUID):
        return str(value)
    if isinstance(value, (_dt.datetime, _dt.date, _dt.time)):
        return value.isoformat()
    if isinstance(value, Decimal):
        return int(value) if value == value.to_integral_value() else float(value)
    if isinstance(value, dict):
        return {k: _to_wire(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_to_wire(v) for v in value]
    return value


def _wire_rows(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [_to_wire(row) for row in rows]


_TABLE_INFO: dict[tuple[str, str, str], tuple[frozenset[str], tuple[str, ...]]] = {}


def _table_info(conn: Any, schema: str, table: str) -> tuple[frozenset[str], tuple[str, ...]]:
    """(json columns, primary key columns) of a table, read once per process."""
    key = (conn.info.dsn, schema, table)
    if key not in _TABLE_INFO:
        with conn.cursor() as cur:
            cur.execute(
                """SELECT a.attname AS name, a.atttypid IN ('json'::regtype, 'jsonb'::regtype) AS is_json,
                          array_position(i.indkey::int2[], a.attnum) AS pk_pos
                     FROM pg_attribute a
                     LEFT JOIN pg_index i ON i.indrelid = a.attrelid AND i.indisprimary
                    WHERE a.attrelid = to_regclass(%s) AND a.attnum > 0 AND NOT a.attisdropped""",
                (_quote_ident(schema, table).as_string(conn),))
            rows = cur.fetchall()
        if not rows:
            raise RuntimeError(f"relation {schema}.{table} does not exist")
        _TABLE_INFO[key] = (
            frozenset(row["name"] for row in rows if row["is_json"]),
            tuple(row["name"] for row in sorted((row for row in rows if row["pk_pos"] is not None),
                                                key=lambda row: row["pk_pos"])))
    return _TABLE_INFO[key]


def _adapt(value: Any, is_json: bool) -> Any:
    """Bind a Python value; JSON columns always receive JSON (also for lists and plain strings)."""
    if value is None:
        return None
    if is_json or isinstance(value, dict):
        from psycopg.types.json import Jsonb
        return Jsonb(value, dumps=lambda obj: json.dumps(obj, default=str))
    return value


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
                "(SportReel uses Cloudflare R2; legacy storage bucket APIs are removed)."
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


def _parse_select(columns: str | None) -> sql.Composable:
    if not columns or columns.strip() in ("", "*"):
        return sql.SQL("*")
    if "(" in columns:
        raise ValueError(f"Embedded resources are not supported by the Cloud SQL client: {columns}")
    parts = [p.strip() for p in columns.split(",") if p.strip()]
    if not parts:
        return sql.SQL("*")
    return _comma(_quote_col(p) for p in parts)


class _NotFilter:
    """Both spellings of negation: ``.not_.is_(col, val)`` and ``.not_(col, op, val)``."""

    def __init__(self, query: "_PgQueryBuilder") -> None:
        self._query = query

    def __call__(self, col: str, op: str, val: Any) -> "_PgQueryBuilder":
        self._query._filters.append(("not", col, (op.rstrip("_"), val)))
        return self._query

    def __getattr__(self, op: str):
        if op.rstrip("_") not in _FILTER_OPS:
            raise AttributeError(op)
        return lambda col, val: self(col, op, val)


_COMPARISONS = {"eq": "=", "neq": "<>", "gt": ">", "gte": ">=", "lt": "<", "lte": "<=", "like": "LIKE", "ilike": "ILIKE"}
_IS_VALUES = {"null": "NULL", "true": "TRUE", "false": "FALSE"}
_FILTER_OPS = {*_COMPARISONS, "is", "in"}


class _PgQueryBuilder:
    def __init__(self, dsn: str, table: str, schema: str = "public") -> None:
        self._dsn = dsn
        self._schema = schema
        self._table = table
        self._action = "select"
        self._select_cols: sql.Composable | None = None
        self._payload: Any = None
        self._on_conflict: str | None = None
        self._ignore_duplicates = False
        self._want_count = False
        self._head_only = False
        self._filters: list[tuple[str, str, Any]] = []
        self._orders: list[sql.Composable] = []
        self._limit_val: int | None = None
        self._offset_val: int | None = None
        self._mode = "many"

    @property
    def _qualified(self) -> sql.Identifier:
        return _quote_ident(*self._schema_and_table())

    @property
    def _returned(self) -> sql.Composable:
        return self._select_cols or sql.SQL("*")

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

    def like(self, col: str, pattern: str) -> "_PgQueryBuilder":
        self._filters.append(("like", col, pattern))
        return self

    @property
    def not_(self) -> _NotFilter:
        return _NotFilter(self)

    def order(self, col: str, desc: bool = False, nullsfirst: bool | None = None) -> "_PgQueryBuilder":
        direction = sql.SQL(" DESC") if desc else sql.SQL(" ASC")
        nulls = sql.SQL("")
        if nullsfirst is True:
            nulls = sql.SQL(" NULLS FIRST")
        elif nullsfirst is False:
            nulls = sql.SQL(" NULLS LAST")
        self._orders.append(_quote_col(col) + direction + nulls)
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

    def _clause(self, op: str, col: str, val: Any, params: list[Any]) -> sql.Composable:
        qcol = _quote_col(col)
        if op in _COMPARISONS:
            params.append(val)
            return sql.SQL("{} {} {}").format(qcol, sql.SQL(_COMPARISONS[op]), sql.Placeholder())
        if op == "is":
            keyword = _IS_VALUES.get("null" if val is None else str(val).lower())
            if keyword is None:
                raise ValueError(f"Unsupported IS value for {col}: {val!r}")
            return sql.SQL("{} IS {}").format(qcol, sql.SQL(keyword))
        if op == "in":
            if not val:
                return sql.SQL("FALSE")
            params.extend(val)
            return sql.SQL("{} IN ({})").format(qcol, _comma(sql.Placeholder() for _ in val))
        if op == "not":
            return sql.SQL("NOT ({})").format(self._clause(val[0], col, val[1], params))
        # A filter that is silently dropped widens an UPDATE or DELETE to other rows.
        raise ValueError(f"Unsupported filter: {op}")

    def _build_where(self, params: list[Any]) -> sql.Composable:
        if not self._filters:
            return sql.SQL("")
        return sql.SQL(" WHERE ") + sql.SQL(" AND ").join(
            self._clause(op, col, val, params) for op, col, val in self._filters)

    def _schema_and_table(self) -> tuple[str, str]:
        if "." in self._table:
            schema, table = self._table.split(".", 1)
            return schema, table
        return self._schema, self._table

    def execute(self) -> PgResponse:
        params: list[Any] = []
        count: int | None = None
        _, row_fac = _require_psycopg()
        with _connect(self._dsn, row_factory=row_fac, autocommit=True) as conn:
            with conn.cursor() as cur:
                if self._action == "select":
                    where_sql = self._build_where(params)
                    if self._want_count:
                        cur.execute(sql.SQL("SELECT COUNT(*) AS c FROM {}{}").format(self._qualified, where_sql), params)
                        row = cur.fetchone()
                        count = int(row["c"]) if row else 0
                        if self._head_only:
                            return PgResponse(data=None, count=count)
                    query = sql.SQL("SELECT {} FROM {}{}").format(self._returned, self._qualified, where_sql)
                    if self._orders:
                        query += sql.SQL(" ORDER BY ") + _comma(self._orders)
                    if self._limit_val is not None:
                        query += sql.SQL(" LIMIT {}").format(sql.Literal(self._limit_val))
                    if self._offset_val is not None:
                        query += sql.SQL(" OFFSET {}").format(sql.Literal(self._offset_val))
                    cur.execute(query, params)
                    rows = cur.fetchall()
                elif self._action in ("insert", "upsert"):
                    items = self._payload if isinstance(self._payload, list) else [self._payload]
                    if not items:
                        return PgResponse(data=[])
                    json_cols, primary_key = _table_info(conn, *self._schema_and_table())
                    cols = list(dict.fromkeys(k for item in items for k in item.keys()))
                    tuples: list[sql.Composable] = []
                    for item in items:
                        vals_sql: list[sql.Composable] = []
                        for c in cols:
                            if c not in item:
                                vals_sql.append(sql.SQL("DEFAULT"))
                            else:
                                params.append(_adapt(item[c], c in json_cols))
                                vals_sql.append(sql.Placeholder())
                        tuples.append(sql.SQL("({})").format(_comma(vals_sql)))
                    query = sql.SQL("INSERT INTO {} ({}) VALUES {}").format(
                        self._qualified, _comma(_quote_ident(c) for c in cols), _comma(tuples))
                    if self._action == "upsert":
                        conflict_cols = _comma(
                            _quote_ident(c.strip())
                            for c in (self._on_conflict or ",".join(primary_key)).split(",")
                            if c.strip()
                        )
                        if self._ignore_duplicates:
                            query += sql.SQL(" ON CONFLICT ({}) DO NOTHING").format(conflict_cols)
                        else:
                            set_clause = _comma(
                                sql.SQL("{0} = EXCLUDED.{0}").format(_quote_ident(c)) for c in cols
                            )
                            query += sql.SQL(" ON CONFLICT ({}) DO UPDATE SET {}").format(conflict_cols, set_clause)
                    query += sql.SQL(" RETURNING {}").format(self._returned)
                    cur.execute(query, params)
                    rows = cur.fetchall()
                elif self._action == "update":
                    entries = list((self._payload or {}).items())
                    if not entries:
                        return PgResponse(data=[])
                    if not self._filters:
                        raise ValueError(f"Refusing to update every row of {self._table}")
                    json_cols, _ = _table_info(conn, *self._schema_and_table())
                    set_parts: list[sql.Composable] = []
                    for k, v in entries:
                        params.append(_adapt(v, k in json_cols))
                        set_parts.append(sql.SQL("{} = {}").format(_quote_ident(k), sql.Placeholder()))
                    where_sql = self._build_where(params)
                    query = sql.SQL("UPDATE {} SET {}{} RETURNING {}").format(
                        self._qualified, _comma(set_parts), where_sql, self._returned)
                    cur.execute(query, params)
                    rows = cur.fetchall()
                elif self._action == "delete":
                    if not self._filters:
                        raise ValueError(f"Refusing to delete every row of {self._table}")
                    where_sql = self._build_where(params)
                    query = sql.SQL("DELETE FROM {}{} RETURNING {}").format(self._qualified, where_sql, self._returned)
                    cur.execute(query, params)
                    rows = cur.fetchall()
                else:
                    raise ValueError(f"Unsupported action: {self._action}")

        rows = _wire_rows(rows)
        if self._mode != "many" and len(rows) > 1:
            raise RuntimeError(f"Multiple rows returned for .{self._mode}()")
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
        named: list[sql.Composable] = []
        for k, v in self._params.items():
            values.append(_adapt(v, False))
            named.append(sql.SQL("{} => {}").format(_quote_ident(k), sql.Placeholder()))
        query = sql.SQL("SELECT * FROM {}({})").format(_quote_ident(self._schema, self._fn), _comma(named))
        _, row_fac = _require_psycopg()
        with _connect(self._dsn, row_factory=row_fac, autocommit=True) as conn:
            with conn.cursor() as cur:
                cur.execute(query, values)
                rows = _wire_rows(cur.fetchall())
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
        with _connect(self._dsn, autocommit=True) as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT 1")
                row = cur.fetchone()
                return bool(row and row[0] == 1)


Client = PgClient


def create_pg_client(*_args: Any, dsn: str | None = None, **_kwargs: Any) -> PgClient:
    """Create a Cloud SQL PostgreSQL client. Ignores legacy (url, key) positional args."""
    return PgClient(dsn=dsn)
