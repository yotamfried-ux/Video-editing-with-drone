/**
 * Thin stub replacing @supabase/supabase-js.
 * Runtime database/auth/storage calls fail loudly with NOT_MIGRATED until wired to Cloud SQL (sportreel_db).
 */

/* eslint-disable @typescript-eslint/no-explicit-any */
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
  auth: {
    getUser: (...args: any[]) => Promise<{ data: { user: any }; error: DbError | null }>;
    admin: Record<string, (...args: any[]) => Promise<DbResult<any>>>;
  };
  storage: {
    from: (bucket: string) => Record<string, (...args: any[]) => Promise<DbResult<any>>>;
  };
}

function notMigrated(): never {
  throw new Error('NOT_MIGRATED: web-api supabaseAdmin requires migration from Supabase to Google Cloud SQL (sportreel_db).');
}

export const supabaseAdmin: SupabaseClient = new Proxy({} as SupabaseClient, {
  get(_target, prop) {
    if (prop === 'then') return undefined;
    return notMigrated;
  },
});
