/**
 * Thin stub replacing @supabase/supabase-js in the mobile app.
 * Runtime auth/db/storage calls fail loudly with NOT_MIGRATED until migrated to the Cloud Run / Cloud SQL API.
 */

/* eslint-disable @typescript-eslint/no-explicit-any */
export interface User {
  id: string;
  email?: string;
  phone?: string;
  user_metadata?: Record<string, any>;
  app_metadata?: Record<string, any>;
  created_at?: string;
  [key: string]: any;
}

export interface Session {
  access_token: string;
  refresh_token: string;
  expires_in?: number;
  expires_at?: number;
  token_type?: string;
  user: User;
}

export interface DbError {
  message: string;
  code?: string;
  status?: number;
}

export interface DbResult<T = any> {
  data: T;
  error: DbError | null;
  count?: number | null;
}

export interface DbQueryBuilder<T = any[]> extends PromiseLike<DbResult<T | null>> {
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
  single: () => Promise<DbResult<any>>;
  maybeSingle: () => Promise<DbResult<any>>;
}

export interface MobileDbClient {
  from: (relation: string) => DbQueryBuilder<any[]>;
  rpc: (fn: string, params?: Record<string, any>) => DbQueryBuilder<any>;
  channel: (...args: any[]) => any;
  removeChannel: (...args: any[]) => any;
  auth: {
    getSession: () => Promise<{ data: { session: Session | null }; error: DbError | null }>;
    getUser: () => Promise<{ data: { user: User | null }; error: DbError | null }>;
    onAuthStateChange: (cb: (event: string, session: Session | null) => void) => {
      data: { subscription: { unsubscribe: () => void } };
    };
    signInWithPassword: (...args: any[]) => Promise<DbResult<{ session: Session; user: User }>>;
    signInWithOtp: (...args: any[]) => Promise<DbResult<any>>;
    signUp: (...args: any[]) => Promise<DbResult<{ session: Session | null; user: User | null }>>;
    signOut: (...args: any[]) => Promise<{ error: DbError | null }>;
    resetPasswordForEmail: (...args: any[]) => Promise<DbResult<any>>;
    updateUser: (...args: any[]) => Promise<DbResult<{ user: User | null }>>;
    setSession: (...args: any[]) => Promise<DbResult<{ session: Session | null; user: User | null }>>;
    verifyOtp: (...args: any[]) => Promise<DbResult<any>>;
  };
  storage: {
    from: (bucket: string) => Record<string, (...args: any[]) => any>;
  };
}

function notMigrated(): never {
  throw new Error('NOT_MIGRATED: SportReel mobile Supabase client has been removed; migrate to Cloud Run API.');
}

export const supabase: MobileDbClient = new Proxy({} as MobileDbClient, {
  get(_target, prop) {
    if (prop === 'then') return undefined;
    return notMigrated;
  },
});
