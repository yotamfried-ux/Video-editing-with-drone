/**
 * Cloud SQL PostgreSQL (pg) data layer replacing the removed @supabase/supabase-js client.
 * Reads DATABASE_URL (or CLOUD_SQL_DATABASE_URL), supporting Cloud SQL Unix sockets (/cloudsql/...).
 * Auth is handled by Firebase Identity Platform (`src/lib/firebase-auth.ts`).
 * Media storage is handled by Cloudflare R2 (`src/lib/r2-storage.ts`).
 */

/* eslint-disable @typescript-eslint/no-explicit-any */
import { Pool, types as pgTypes, type QueryResult } from 'pg';

export interface DbError {
  message: string;
  code?: string;
  details?: string;
  hint?: string;
  status?: number;
}

export interface DbResult<T = any> {
  data: T;
  error: DbError | null;
  count?: number | null;
}

export interface DbQueryBuilder<T = any[]> extends PromiseLike<DbResult<T>> {
  select: (...args: any[]) => DbQueryBuilder<any[]>;
  insert: (...args: any[]) => DbQueryBuilder<any[]>;
  update: (...args: any[]) => DbQueryBuilder<any[]>;
  upsert: (...args: any[]) => DbQueryBuilder<any[]>;
  delete: (...args: any[]) => DbQueryBuilder<any[]>;
  eq: (...args: any[]) => DbQueryBuilder<T>;
  neq: (...args: any[]) => DbQueryBuilder<T>;
  gt: (...args: any[]) => DbQueryBuilder<T>;
  gte: (...args: any[]) => DbQueryBuilder<T>;
  lt: (...args: any[]) => DbQueryBuilder<T>;
  lte: (...args: any[]) => DbQueryBuilder<T>;
  is: (...args: any[]) => DbQueryBuilder<T>;
  in: (...args: any[]) => DbQueryBuilder<T>;
  not: (...args: any[]) => DbQueryBuilder<T>;
  or: (...args: any[]) => DbQueryBuilder<T>;
  ilike: (...args: any[]) => DbQueryBuilder<T>;
  order: (...args: any[]) => DbQueryBuilder<T>;
  limit: (...args: any[]) => DbQueryBuilder<T>;
  range: (...args: any[]) => DbQueryBuilder<T>;
  single: <R = any>() => Promise<DbResult<R>>;
  maybeSingle: <R = any>() => Promise<DbResult<R | null>>;
  returns: <R = any>() => DbQueryBuilder<R>;
}

export interface SupabaseClient {
  from: (relation: string) => DbQueryBuilder<any[]>;
  rpc: (fn: string, params?: Record<string, any>) => DbQueryBuilder<any>;
}

// Rows must look the way PostgREST returned them: every caller (and the mobile app) was written against
// that JSON. node-pg's defaults turn DATE into a Date at local midnight (a different calendar day once it is
// serialised), and int8/numeric into strings.
const toIsoTimestamp = (raw: string): string => {
  const date = new Date(/[+-]\d{2}(:?\d{2})?$/.test(raw) ? raw.replace(/([+-]\d{2})$/, '$1:00') : `${raw}Z`);
  return Number.isNaN(date.getTime()) ? raw : date.toISOString();
};
const TYPE_PARSERS = new Map<number, (raw: string) => unknown>([
  [1082, (raw) => raw], // date
  [1114, toIsoTimestamp], // timestamp
  [1184, toIsoTimestamp], // timestamptz
  [20, Number], // int8
  [1700, Number], // numeric
]);
const postgrestTypes = {
  getTypeParser: (oid: number, format?: any) =>
    (format !== 'binary' && TYPE_PARSERS.get(oid)) || pgTypes.getTypeParser(oid, format),
};

const IDENT_RE = /^[a-zA-Z_][a-zA-Z0-9_]*$/;

function quoteIdent(name: string): string {
  if (!IDENT_RE.test(name)) {
    throw new Error(`Invalid SQL identifier: ${name}`);
  }
  return `"${name}"`;
}

function quoteCol(col: string): string {
  const trimmed = col.trim();
  if (trimmed === '*') return '*';
  return trimmed
    .split('.')
    .map((p) => (p === '*' ? '*' : quoteIdent(p)))
    .join('.');
}

function toDbError(err: unknown): DbError {
  if (err && typeof err === 'object') {
    const e = err as { message?: string; code?: string; detail?: string; hint?: string; status?: number };
    return {
      message: e.message ?? 'Database query failed',
      code: e.code,
      details: e.detail,
      hint: e.hint,
      status: e.status ?? 500,
    };
  }
  return { message: String(err), status: 500 };
}

export function getDatabaseUrl(): string | undefined {
  const url = process.env.DATABASE_URL?.trim() || process.env.CLOUD_SQL_DATABASE_URL?.trim();
  return url && url.length > 0 ? url : undefined;
}

const pools = new Map<string, Pool>();

export function getPgPool(): Pool {
  const connectionString = getDatabaseUrl();
  if (!connectionString) {
    throw new Error('DATABASE_URL (or CLOUD_SQL_DATABASE_URL) is not configured for Cloud SQL (sportreel_db).');
  }
  let pool = pools.get(connectionString);
  if (!pool) {
    pool = new Pool({
      connectionString,
      types: postgrestTypes as any,
      max: Number(process.env.PG_POOL_MAX ?? 10),
      idleTimeoutMillis: 30_000,
      connectionTimeoutMillis: 5_000,
    });
    pools.set(connectionString, pool);
  }
  return pool;
}

export async function pgQuery<T extends Record<string, any> = Record<string, any>>(
  text: string,
  values?: unknown[],
): Promise<QueryResult<T>> {
  return getPgPool().query<T>(text, values);
}

export async function pingDatabase(): Promise<boolean> {
  const res = await pgQuery<{ ok: number }>('SELECT 1 AS ok');
  return res.rows.length > 0 && res.rows[0].ok === 1;
}

function parseSelectList(columns?: string): string {
  if (!columns || columns.trim() === '' || columns.trim() === '*') return '*';
  // Embedded relations (`reels(sport)`) were a PostgREST feature. Refuse them: dropping them silently
  // returned rows without the data the caller asked for.
  if (/[()]/.test(columns)) throw new Error(`Embedded selects are not supported: ${columns}`);
  const parts = columns
    .split(',')
    .map((p) => p.trim())
    .filter(Boolean);
  if (parts.length === 0) return '*';
  return parts.map(quoteCol).join(', ');
}

function parseOrExpression(expr: string, addParam: (v: unknown) => string): string {
  const branches = expr
    .split(',')
    .map((b) => b.trim())
    .filter(Boolean);
  const sqlBranches = branches.map((b) => {
    const [col, op, ...rest] = b.split('.');
    const rawVal = rest.join('.');
    const qCol = quoteCol(col);
    switch (op) {
      case 'eq':
        return `${qCol} = ${addParam(rawVal)}`;
      case 'neq':
        return `${qCol} <> ${addParam(rawVal)}`;
      case 'gt':
        return `${qCol} > ${addParam(rawVal)}`;
      case 'gte':
        return `${qCol} >= ${addParam(rawVal)}`;
      case 'lt':
        return `${qCol} < ${addParam(rawVal)}`;
      case 'lte':
        return `${qCol} <= ${addParam(rawVal)}`;
      case 'ilike':
        return `${qCol} ILIKE ${addParam(rawVal)}`;
      case 'is':
        if (rawVal.toLowerCase() === 'null') return `${qCol} IS NULL`;
        if (rawVal.toLowerCase() === 'true') return `${qCol} IS TRUE`;
        if (rawVal.toLowerCase() === 'false') return `${qCol} IS FALSE`;
        return `${qCol} IS NOT DISTINCT FROM ${addParam(rawVal)}`;
      default:
        return `${qCol} = ${addParam(rawVal)}`;
    }
  });
  return `(${sqlBranches.join(' OR ')})`;
}

interface TableMeta {
  jsonColumns: Set<string>;
  primaryKey: string[];
}
const tableMeta = new Map<string, Promise<TableMeta>>();

/** Column facts the SQL needs (json columns, primary key), read once per table and process. */
function getTableMeta(qualifiedTable: string): Promise<TableMeta> {
  let meta = tableMeta.get(qualifiedTable);
  if (!meta) {
    meta = pgQuery<{ name: string; json: boolean; pk: number | null }>(
      `SELECT a.attname AS name,
              a.atttypid IN ('json'::regtype, 'jsonb'::regtype) AS json,
              array_position(i.indkey::int2[], a.attnum)::int AS pk
         FROM pg_attribute a
         LEFT JOIN pg_index i ON i.indrelid = a.attrelid AND i.indisprimary
        WHERE a.attrelid = $1::regclass AND a.attnum > 0 AND NOT a.attisdropped`,
      [qualifiedTable],
    ).then(({ rows }) => ({
      jsonColumns: new Set(rows.filter((row) => row.json).map((row) => row.name)),
      primaryKey: rows
        .filter((row) => row.pk !== null)
        .sort((a, b) => Number(a.pk) - Number(b.pk))
        .map((row) => row.name),
    }));
    // A failed lookup must not poison later requests.
    meta.catch(() => tableMeta.delete(qualifiedTable));
    tableMeta.set(qualifiedTable, meta);
  }
  return meta;
}

interface FunctionMeta {
  returnsSet: boolean;
  returnsRow: boolean;
  jsonArgs: Set<string>;
}
const functionMeta = new Map<string, Promise<FunctionMeta>>();

function getFunctionMeta(fn: string): Promise<FunctionMeta> {
  let meta = functionMeta.get(fn);
  if (!meta) {
    meta = pgQuery<{ returns_set: boolean; returns_row: boolean; json_args: string[] | null }>(
      `SELECT p.proretset AS returns_set,
              (t.typtype = 'c' OR p.prorettype = 'record'::regtype) AS returns_row,
              ARRAY(SELECT p.proargnames[i]
                      FROM generate_subscripts(p.proargtypes::oid[], 1) WITH ORDINALITY AS g(sub, i)
                     WHERE (p.proargtypes::oid[])[g.sub] IN ('json'::regtype, 'jsonb'::regtype)) AS json_args
         FROM pg_proc p JOIN pg_type t ON t.oid = p.prorettype
        WHERE p.proname = $1 AND p.pronamespace = 'public'::regnamespace`,
      [fn],
    ).then(({ rows }) => ({
      returnsSet: rows[0]?.returns_set ?? false,
      returnsRow: rows[0]?.returns_row ?? false,
      jsonArgs: new Set(rows.flatMap((row) => row.json_args ?? [])),
    }));
    meta.catch(() => functionMeta.delete(fn));
    functionMeta.set(fn, meta);
  }
  return meta;
}

// node-pg writes a JS array as a Postgres array literal, which a jsonb column rejects.
const toJsonParam = (value: unknown): unknown => (value === null ? null : JSON.stringify(value));

const multipleRowsError = (count: number): DbError => ({
  message: 'JSON object requested, multiple (or no) rows returned',
  code: 'PGRST116',
  details: `${count} rows`,
  status: 406,
});

interface FilterClause {
  sql: (addParam: (v: unknown) => string) => string;
}

class PgTableQueryBuilder<T = any[]> implements DbQueryBuilder<T> {
  private readonly relation: string;
  private action: 'select' | 'insert' | 'update' | 'upsert' | 'delete' = 'select';
  private selectCols = '*';
  private wantReturning = false;
  private wantCount = false;
  private headOnly = false;
  private payload: Record<string, any> | Record<string, any>[] | null = null;
  private upsertOpts?: { onConflict?: string; ignoreDuplicates?: boolean };
  private filters: FilterClause[] = [];
  private orders: string[] = [];
  private limitVal?: number;
  private offsetVal?: number;
  private mode: 'many' | 'single' | 'maybeSingle' = 'many';

  constructor(relation: string) {
    this.relation = relation;
  }

  private get qualifiedTable(): string {
    if (this.relation.includes('.')) {
      const [s, t] = this.relation.split('.', 2);
      return `${quoteIdent(s)}.${quoteIdent(t)}`;
    }
    return `"public".${quoteIdent(this.relation)}`;
  }

  select(columns = '*', options?: { count?: string; head?: boolean }): DbQueryBuilder<any[]> {
    this.selectCols = parseSelectList(columns);
    if (this.action !== 'select') this.wantReturning = true;
    if (options?.count) this.wantCount = true;
    if (options?.head) this.headOnly = true;
    return this as unknown as DbQueryBuilder<any[]>;
  }

  insert(values: Record<string, any> | Record<string, any>[]): DbQueryBuilder<any[]> {
    this.action = 'insert';
    this.payload = values;
    return this as unknown as DbQueryBuilder<any[]>;
  }

  update(values: Record<string, any>): DbQueryBuilder<any[]> {
    this.action = 'update';
    this.payload = values;
    return this as unknown as DbQueryBuilder<any[]>;
  }

  upsert(
    values: Record<string, any> | Record<string, any>[],
    options?: { onConflict?: string; ignoreDuplicates?: boolean },
  ): DbQueryBuilder<any[]> {
    this.action = 'upsert';
    this.payload = values;
    this.upsertOpts = options;
    return this as unknown as DbQueryBuilder<any[]>;
  }

  delete(): DbQueryBuilder<any[]> {
    this.action = 'delete';
    return this as unknown as DbQueryBuilder<any[]>;
  }

  eq(col: string, val: unknown): DbQueryBuilder<T> {
    this.filters.push({ sql: (p) => `${quoteCol(col)} = ${p(val)}` });
    return this;
  }

  neq(col: string, val: unknown): DbQueryBuilder<T> {
    this.filters.push({ sql: (p) => `${quoteCol(col)} <> ${p(val)}` });
    return this;
  }

  gt(col: string, val: unknown): DbQueryBuilder<T> {
    this.filters.push({ sql: (p) => `${quoteCol(col)} > ${p(val)}` });
    return this;
  }

  gte(col: string, val: unknown): DbQueryBuilder<T> {
    this.filters.push({ sql: (p) => `${quoteCol(col)} >= ${p(val)}` });
    return this;
  }

  lt(col: string, val: unknown): DbQueryBuilder<T> {
    this.filters.push({ sql: (p) => `${quoteCol(col)} < ${p(val)}` });
    return this;
  }

  lte(col: string, val: unknown): DbQueryBuilder<T> {
    this.filters.push({ sql: (p) => `${quoteCol(col)} <= ${p(val)}` });
    return this;
  }

  is(col: string, val: boolean | null): DbQueryBuilder<T> {
    this.filters.push({
      sql: () => {
        if (val === null) return `${quoteCol(col)} IS NULL`;
        return val ? `${quoteCol(col)} IS TRUE` : `${quoteCol(col)} IS FALSE`;
      },
    });
    return this;
  }

  in(col: string, vals: unknown[]): DbQueryBuilder<T> {
    this.filters.push({
      sql: (p) => {
        if (!Array.isArray(vals) || vals.length === 0) return 'FALSE';
        return `${quoteCol(col)} IN (${vals.map((v) => p(v)).join(', ')})`;
      },
    });
    return this;
  }

  not(col: string, op: string, val: unknown): DbQueryBuilder<T> {
    this.filters.push({
      sql: (p) => {
        const q = quoteCol(col);
        if (op === 'is' && val === null) return `${q} IS NOT NULL`;
        if (op === 'in' && Array.isArray(val)) {
          return val.length === 0 ? 'TRUE' : `${q} NOT IN (${val.map((v) => p(v)).join(', ')})`;
        }
        return `NOT (${q} = ${p(val)})`;
      },
    });
    return this;
  }

  or(expr: string): DbQueryBuilder<T> {
    this.filters.push({ sql: (p) => parseOrExpression(expr, p) });
    return this;
  }

  ilike(col: string, pattern: string): DbQueryBuilder<T> {
    this.filters.push({ sql: (p) => `${quoteCol(col)} ILIKE ${p(pattern)}` });
    return this;
  }

  order(col: string, opts?: { ascending?: boolean; nullsFirst?: boolean }): DbQueryBuilder<T> {
    const dir = opts?.ascending === false ? 'DESC' : 'ASC';
    const nulls = opts?.nullsFirst === true ? ' NULLS FIRST' : opts?.nullsFirst === false ? ' NULLS LAST' : '';
    this.orders.push(`${quoteCol(col)} ${dir}${nulls}`);
    return this;
  }

  limit(count: number): DbQueryBuilder<T> {
    this.limitVal = count;
    return this;
  }

  range(from: number, to: number): DbQueryBuilder<T> {
    this.offsetVal = Math.max(0, from);
    this.limitVal = Math.max(0, to - from + 1);
    return this;
  }

  returns<R = any>(): DbQueryBuilder<R> {
    return this as unknown as DbQueryBuilder<R>;
  }

  async single<R = any>(): Promise<DbResult<R>> {
    this.mode = 'single';
    return this.execute();
  }

  async maybeSingle<R = any>(): Promise<DbResult<R | null>> {
    this.mode = 'maybeSingle';
    return this.execute();
  }

  then<TResult1 = DbResult<T>, TResult2 = never>(
    onfulfilled?: ((value: DbResult<T>) => TResult1 | PromiseLike<TResult1>) | null,
    onrejected?: ((reason: any) => TResult2 | PromiseLike<TResult2>) | null,
  ): Promise<TResult1 | TResult2> {
    return (this.execute() as Promise<DbResult<T>>).then(onfulfilled, onrejected);
  }

  private async execute(): Promise<DbResult<any>> {
    const params: unknown[] = [];
    const addParam = (v: unknown) => {
      params.push(v);
      return `$${params.length}`;
    };

    try {
      const whereSql =
        this.filters.length > 0
          ? ` WHERE ${this.filters.map((f) => f.sql(addParam)).join(' AND ')}`
          : '';
      let sql = '';
      let count: number | null = null;

      if (this.action === 'select') {
        if (this.wantCount) {
          const cRes = await pgQuery<{ c: string }>(
            `SELECT COUNT(*)::text AS c FROM ${this.qualifiedTable}${whereSql}`,
            params,
          );
          count = Number(cRes.rows[0]?.c ?? 0);
          if (this.headOnly) return { data: null, error: null, count };
        }
        sql = `SELECT ${this.selectCols} FROM ${this.qualifiedTable}${whereSql}`;
        if (this.orders.length > 0) sql += ` ORDER BY ${this.orders.join(', ')}`;
        if (this.limitVal !== undefined) sql += ` LIMIT ${Math.floor(this.limitVal)}`;
        if (this.offsetVal !== undefined) sql += ` OFFSET ${Math.floor(this.offsetVal)}`;
      } else if (this.action === 'insert' || this.action === 'upsert') {
        const rows = Array.isArray(this.payload) ? this.payload : this.payload ? [this.payload] : [];
        if (rows.length === 0) return { data: [], error: null };
        const { jsonColumns, primaryKey } = await getTableMeta(this.qualifiedTable);
        const cols = Array.from(new Set(rows.flatMap((r) => Object.keys(r))));
        const colList = cols.map(quoteIdent).join(', ');
        const tuples = rows
          .map((r) => `(${cols.map((c) => (r[c] === undefined ? 'DEFAULT' : addParam(jsonColumns.has(c) ? toJsonParam(r[c]) : r[c]))).join(', ')})`)
          .join(', ');
        sql = `INSERT INTO ${this.qualifiedTable} (${colList}) VALUES ${tuples}`;
        if (this.action === 'upsert') {
          const conflictCols = (this.upsertOpts?.onConflict ?? (primaryKey.join(',') || 'id'))
            .split(',')
            .map((c) => quoteIdent(c.trim()))
            .join(', ');
          if (this.upsertOpts?.ignoreDuplicates) {
            sql += ` ON CONFLICT (${conflictCols}) DO NOTHING`;
          } else {
            const setClause = cols.map((c) => `${quoteIdent(c)} = EXCLUDED.${quoteIdent(c)}`).join(', ');
            sql += ` ON CONFLICT (${conflictCols}) DO UPDATE SET ${setClause}`;
          }
        }
        if (this.wantReturning || this.mode === 'single' || this.mode === 'maybeSingle') {
          sql += ` RETURNING ${this.selectCols}`;
        }
      } else if (this.action === 'update') {
        const entries = Object.entries((this.payload ?? {}) as Record<string, unknown>).filter(([, v]) => v !== undefined);
        if (entries.length === 0) return { data: null, error: null };
        const { jsonColumns } = await getTableMeta(this.qualifiedTable);
        const updParams: unknown[] = [];
        const addUpd = (v: unknown) => {
          updParams.push(v);
          return `$${updParams.length}`;
        };
        const setParts = entries.map(([k, v]) => `${quoteIdent(k)} = ${addUpd(jsonColumns.has(k) ? toJsonParam(v) : v)}`);
        const updWhere =
          this.filters.length > 0
            ? ` WHERE ${this.filters.map((f) => f.sql(addUpd)).join(' AND ')}`
            : '';
        params.length = 0;
        params.push(...updParams);
        sql = `UPDATE ${this.qualifiedTable} SET ${setParts.join(', ')}${updWhere}`;
        if (this.wantReturning || this.mode === 'single' || this.mode === 'maybeSingle') {
          sql += ` RETURNING ${this.selectCols}`;
        }
      } else if (this.action === 'delete') {
        sql = `DELETE FROM ${this.qualifiedTable}${whereSql}`;
        if (this.wantReturning || this.mode === 'single' || this.mode === 'maybeSingle') {
          sql += ` RETURNING ${this.selectCols}`;
        }
      }

      const res = await pgQuery(sql, params);
      if (this.mode !== 'many' && res.rows.length > 1) {
        return { data: null, error: multipleRowsError(res.rows.length), count };
      }
      if (this.mode === 'single') {
        if (res.rows.length === 0) {
          return { data: null, error: { message: 'No rows returned', code: 'PGRST116', status: 406 }, count };
        }
        return { data: res.rows[0], error: null, count };
      }
      if (this.mode === 'maybeSingle') {
        return { data: res.rows[0] ?? null, error: null, count };
      }
      return { data: res.rows, error: null, count };
    } catch (err) {
      return { data: null, error: toDbError(err) };
    }
  }
}

class PgRpcQueryBuilder<T = any> implements DbQueryBuilder<T> {
  private readonly fn: string;
  private readonly args: Record<string, unknown>;
  private mode: 'default' | 'single' | 'maybeSingle' = 'default';

  constructor(fn: string, args: Record<string, unknown> = {}) {
    this.fn = fn;
    this.args = args;
  }

  select(): DbQueryBuilder<any[]> { return this as any; }
  insert(): DbQueryBuilder<any[]> { return this as any; }
  update(): DbQueryBuilder<any[]> { return this as any; }
  upsert(): DbQueryBuilder<any[]> { return this as any; }
  delete(): DbQueryBuilder<any[]> { return this as any; }
  eq(): DbQueryBuilder<T> { return this; }
  neq(): DbQueryBuilder<T> { return this; }
  gt(): DbQueryBuilder<T> { return this; }
  gte(): DbQueryBuilder<T> { return this; }
  lt(): DbQueryBuilder<T> { return this; }
  lte(): DbQueryBuilder<T> { return this; }
  is(): DbQueryBuilder<T> { return this; }
  in(): DbQueryBuilder<T> { return this; }
  not(): DbQueryBuilder<T> { return this; }
  or(): DbQueryBuilder<T> { return this; }
  ilike(): DbQueryBuilder<T> { return this; }
  order(): DbQueryBuilder<T> { return this; }
  limit(): DbQueryBuilder<T> { return this; }
  range(): DbQueryBuilder<T> { return this; }
  returns<R = any>(): DbQueryBuilder<R> { return this as unknown as DbQueryBuilder<R>; }

  async single<R = any>(): Promise<DbResult<R>> {
    this.mode = 'single';
    return this.execute();
  }

  async maybeSingle<R = any>(): Promise<DbResult<R | null>> {
    this.mode = 'maybeSingle';
    return this.execute();
  }

  then<TResult1 = DbResult<T>, TResult2 = never>(
    onfulfilled?: ((value: DbResult<T>) => TResult1 | PromiseLike<TResult1>) | null,
    onrejected?: ((reason: any) => TResult2 | PromiseLike<TResult2>) | null,
  ): Promise<TResult1 | TResult2> {
    return (this.execute() as Promise<DbResult<T>>).then(onfulfilled, onrejected);
  }

  private async execute(): Promise<DbResult<any>> {
    try {
      const meta = await getFunctionMeta(this.fn);
      const entries = Object.entries(this.args)
        .filter(([, v]) => v !== undefined)
        .map(([k, v]) => [k, meta.jsonArgs.has(k) ? toJsonParam(v) : v] as const);
      const values: unknown[] = [];
      const named = entries.map(([k, v]) => {
        values.push(v);
        return `${quoteIdent(k)} => $${values.length}`;
      });
      const sql = `SELECT * FROM "public".${quoteIdent(this.fn)}(${named.join(', ')})`;
      const res = await pgQuery(sql, values);
      const rows = res.rows;
      if (this.mode === 'single') {
        if (rows.length === 0) {
          return { data: null, error: { message: 'No rows returned', code: 'PGRST116', status: 406 } };
        }
        return { data: rows[0], error: null };
      }
      if (this.mode === 'maybeSingle') {
        return { data: rows[0] ?? null, error: null };
      }
      if (!meta.returnsSet) {
        // PostgREST returned a bare value for scalars and an object for a single composite row.
        const row = rows[0] ?? null;
        return { data: meta.returnsRow ? row : (row?.[this.fn] ?? null), error: null };
      }
      return { data: rows, error: null };
    } catch (err) {
      return { data: null, error: toDbError(err) };
    }
  }
}

export const supabaseAdmin: SupabaseClient = {
  from: (relation: string) => new PgTableQueryBuilder(relation),
  rpc: (fn: string, params?: Record<string, any>) => new PgRpcQueryBuilder(fn, params ?? {}),
};
