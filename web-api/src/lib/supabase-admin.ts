import { Pool } from 'pg';

let _pool: Pool | null = null;

function getPool(): Pool {
  if (!_pool) {
    const connStr = process.env.DATABASE_URL || process.env.CLOUD_SQL_DATABASE_URL || '';
    _pool = new Pool({
      connectionString: connStr,
      max: 5,
    });
  }
  return _pool;
}

type Filter = { op: string; col: string; val: unknown };
// eslint-disable-next-line @typescript-eslint/no-explicit-any
type QueryResult<T = any> = {
  data: T;
  error: { message: string; code?: string } | null;
  count?: number | null;
};

function ident(name: string): string {
  if (!/^[a-zA-Z_][a-zA-Z0-9_]*$/.test(name)) {
    throw new Error(`Invalid SQL identifier: ${name}`);
  }
  return `"${name}"`;
}

function buildSelectCols(table: string, cols?: string): string {
  if (!cols || cols.trim() === '*') return '*';
  const parts = cols.split(',').map((s) => s.trim()).filter(Boolean);
  return parts
    .map((p) => {
      const joinMatch = p.match(/^([a-zA-Z0-9_]+)\(([^)]+)\)$/);
      if (joinMatch) {
        const rel = joinMatch[1];
        const relCols = joinMatch[2].split(',').map((c) => c.trim()).filter(Boolean);
        const objArgs = relCols.map((c) => `'${c}', r.${ident(c)}`).join(', ');
        if (rel === 'reels' && table === 'payments') {
          return `(SELECT json_build_object(${objArgs}) FROM "reels" r WHERE r."id" = ${ident(table)}."reel_id" LIMIT 1) AS ${ident(rel)}`;
        }
        return `NULL::json AS ${ident(rel)}`;
      }
      return ident(p);
    })
    .join(', ');
}

// eslint-disable-next-line @typescript-eslint/no-explicit-any
class PgQueryBuilder<T = any[]> implements PromiseLike<QueryResult<T>> {
  private table: string;
  private mode: 'select' | 'insert' | 'update' | 'upsert' | 'delete' = 'select';
  private selectCols = '*';
  private selectOpts?: { count?: string; head?: boolean };
  private payload: unknown = null;
  private onConflictCol?: string;
  private filters: Filter[] = [];
  private orderBy: string[] = [];
  private limitVal?: number;
  private offsetVal?: number;
  private wantSingle = false;
  private wantMaybeSingle = false;
  private wantReturning = false;

  constructor(table: string) {
    this.table = table;
  }

  select(cols = '*', opts?: { count?: string; head?: boolean }) {
    if (this.mode === 'insert' || this.mode === 'update' || this.mode === 'upsert') {
      this.wantReturning = true;
      this.selectCols = cols;
    } else {
      this.mode = 'select';
      this.selectCols = cols;
      this.selectOpts = opts;
    }
    return this;
  }

  insert(rows: unknown) {
    this.mode = 'insert';
    this.payload = rows;
    return this;
  }

  update(vals: Record<string, unknown>) {
    this.mode = 'update';
    this.payload = vals;
    return this;
  }

  upsert(rows: unknown, opts?: { onConflict?: string }) {
    this.mode = 'upsert';
    this.payload = rows;
    this.onConflictCol = opts?.onConflict;
    return this;
  }

  delete() {
    this.mode = 'delete';
    return this;
  }

  eq(col: string, val: unknown) { this.filters.push({ op: '=', col, val }); return this; }
  neq(col: string, val: unknown) { this.filters.push({ op: '<>', col, val }); return this; }
  gt(col: string, val: unknown) { this.filters.push({ op: '>', col, val }); return this; }
  gte(col: string, val: unknown) { this.filters.push({ op: '>=', col, val }); return this; }
  lt(col: string, val: unknown) { this.filters.push({ op: '<', col, val }); return this; }
  lte(col: string, val: unknown) { this.filters.push({ op: '<=', col, val }); return this; }
  in(col: string, vals: unknown[]) { this.filters.push({ op: 'IN', col, val: vals }); return this; }
  is(col: string, val: unknown) { this.filters.push({ op: 'IS', col, val }); return this; }
  not(col: string, op: string, val: unknown) { this.filters.push({ op: `NOT_${op.toUpperCase()}`, col, val }); return this; }
  or(expr: string) { this.filters.push({ op: 'OR_RAW', col: expr, val: null }); return this; }

  order(col: string, opts?: { ascending?: boolean }) {
    this.orderBy.push(`${ident(col)} ${opts?.ascending === false ? 'DESC' : 'ASC'}`);
    return this;
  }

  limit(n: number) { this.limitVal = n; return this; }
  range(from: number, to: number) {
    this.offsetVal = from;
    this.limitVal = Math.max(1, to - from + 1);
    return this;
  }

  // eslint-disable-next-line @typescript-eslint/no-explicit-any
  single(): PgQueryBuilder<any> { this.wantSingle = true; return this as unknown as PgQueryBuilder<any>; }
  // eslint-disable-next-line @typescript-eslint/no-explicit-any
  maybeSingle(): PgQueryBuilder<any> { this.wantMaybeSingle = true; return this as unknown as PgQueryBuilder<any>; }
  returns<U>(): PgQueryBuilder<U> { return this as unknown as PgQueryBuilder<U>; }

  private buildWhere(params: unknown[]): string {
    if (!this.filters.length) return '';
    const clauses: string[] = [];
    for (const f of this.filters) {
      if (f.op === 'IS') {
        clauses.push(`${ident(f.col)} IS ${f.val === null ? 'NULL' : 'NOT NULL'}`);
      } else if (f.op === 'NOT_IS') {
        clauses.push(`${ident(f.col)} IS NOT ${f.val === null ? 'NULL' : 'FALSE'}`);
      } else if (f.op === 'IN') {
        const arr = Array.isArray(f.val) ? f.val : [];
        if (!arr.length) { clauses.push('FALSE'); continue; }
        params.push(arr);
        clauses.push(`${ident(f.col)} = ANY($${params.length})`);
      } else if (f.op === 'OR_RAW') {
        clauses.push('TRUE');
      } else {
        params.push(f.val);
        clauses.push(`${ident(f.col)} ${f.op} $${params.length}`);
      }
    }
    return ` WHERE ${clauses.join(' AND ')}`;
  }

  private async exec(): Promise<QueryResult<any>> {
    try {
      const pool = getPool();
      const params: unknown[] = [];
      const tbl = ident(this.table);
      let sql = '';

      if (this.mode === 'select') {
        const colsSql = this.selectOpts?.head ? 'count(*)::int AS __cnt' : buildSelectCols(this.table, this.selectCols);
        sql = `SELECT ${colsSql} FROM ${tbl}${this.buildWhere(params)}`;
        if (this.orderBy.length) sql += ` ORDER BY ${this.orderBy.join(', ')}`;
        if (this.limitVal !== undefined) sql += ` LIMIT ${Number(this.limitVal)}`;
        if (this.offsetVal !== undefined) sql += ` OFFSET ${Number(this.offsetVal)}`;
      } else if (this.mode === 'insert' || this.mode === 'upsert') {
        const rows = Array.isArray(this.payload) ? this.payload : [this.payload];
        const first = rows[0] as Record<string, unknown>;
        const keys = Object.keys(first);
        const colsSql = keys.map(ident).join(', ');
        const valuesGroups = rows.map((row) => {
          const r = row as Record<string, unknown>;
          const placeholders = keys.map((k) => {
            params.push(r[k] ?? null);
            return `$${params.length}`;
          });
          return `(${placeholders.join(', ')})`;
        });
        sql = `INSERT INTO ${tbl} (${colsSql}) VALUES ${valuesGroups.join(', ')}`;
        if (this.mode === 'upsert' && this.onConflictCol) {
          const conflictCols = this.onConflictCol.split(',').map((c) => ident(c.trim())).join(', ');
          const updates = keys.map((k) => `${ident(k)} = EXCLUDED.${ident(k)}`).join(', ');
          sql += ` ON CONFLICT (${conflictCols}) DO UPDATE SET ${updates}`;
        }
        if (this.wantReturning || this.wantSingle || this.wantMaybeSingle) {
          sql += ` RETURNING ${buildSelectCols(this.table, this.selectCols)}`;
        }
      } else if (this.mode === 'update') {
        const vals = this.payload as Record<string, unknown>;
        const keys = Object.keys(vals);
        const sets = keys.map((k) => {
          params.push(vals[k] ?? null);
          return `${ident(k)} = $${params.length}`;
        });
        sql = `UPDATE ${tbl} SET ${sets.join(', ')}${this.buildWhere(params)}`;
        if (this.wantReturning || this.wantSingle || this.wantMaybeSingle) {
          sql += ` RETURNING ${buildSelectCols(this.table, this.selectCols)}`;
        }
      } else if (this.mode === 'delete') {
        sql = `DELETE FROM ${tbl}${this.buildWhere(params)}`;
        if (this.wantReturning) {
          sql += ` RETURNING ${buildSelectCols(this.table, this.selectCols)}`;
        }
      }

      const res = await pool.query(sql, params);
      if (this.selectOpts?.head) {
        return { data: null, count: Number(res.rows[0]?.__cnt ?? 0), error: null };
      }
      if (this.wantSingle) {
        if (!res.rows.length) return { data: null, error: { message: 'Row not found', code: 'PGRST116' } };
        return { data: res.rows[0], error: null };
      }
      if (this.wantMaybeSingle) {
        return { data: res.rows[0] ?? null, error: null };
      }
      return { data: res.rows, count: res.rowCount, error: null };
    } catch (err) {
      const msg = err instanceof Error ? err.message : String(err);
      return { data: null, error: { message: msg } };
    }
  }

  then<TResult1 = QueryResult<T>, TResult2 = never>(
    onfulfilled?: ((value: QueryResult<T>) => TResult1 | PromiseLike<TResult1>) | null,
    onrejected?: ((reason: unknown) => TResult2 | PromiseLike<TResult2>) | null
  ): Promise<TResult1 | TResult2> {
    return this.exec().then(onfulfilled, onrejected);
  }
}

export const supabaseAdmin = {
  from(table: string) {
    return new PgQueryBuilder(table);
  },
  // eslint-disable-next-line @typescript-eslint/no-explicit-any
  async rpc(fn: string, args: Record<string, unknown> = {}): Promise<QueryResult<any>> {
    try {
      const pool = getPool();
      const entries = Object.entries(args);
      const params = entries.map(([, v]) => v);
      const argSql = entries.map(([k], i) => `${ident(k)} => $${i + 1}`).join(', ');
      const sql = `SELECT * FROM public.${ident(fn)}(${argSql})`;
      const res = await pool.query(sql, params);
      return { data: res.rows.length === 1 ? res.rows[0] : res.rows, error: null };
    } catch (err) {
      return { data: null, error: { message: err instanceof Error ? err.message : String(err) } };
    }
  },
  storage: {
    from(_bucket: string) {
      return {
        // eslint-disable-next-line @typescript-eslint/no-explicit-any
        async list(_prefix?: string, _opts?: Record<string, unknown>): Promise<QueryResult<any[]>> { return { data: [], error: null }; },
        // eslint-disable-next-line @typescript-eslint/no-explicit-any
        async remove(_paths: string[]): Promise<QueryResult<any[]>> { return { data: [], error: null }; },
        async createSignedUrl(_path: string, _exp: number) { return { data: { signedUrl: '' }, error: null }; },
      };
    },
  },
};
