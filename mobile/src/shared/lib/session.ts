/**
 * Firebase Identity Platform compatibility adapter for existing mobile imports.
 * Auth uses Firebase JS SDK (SportReel tenant, email+password, email verification, TOTP MFA only).
 * No SMS / phone auth and no direct DB access from the client app (data goes through web-api).
 */

/* eslint-disable @typescript-eslint/no-explicit-any */
import { authErrorMessage } from './authErrors';
import {
  authReady,
  firebaseAuth,
  getCurrentIdToken,
  onAuthStateChanged,
  sendResetEmail,
  signInWithEmail,
  signOutFirebase,
  signUpWithEmail,
  type FirebaseUser,
} from './firebase';

export interface User {
  id: string;
  email?: string;
  email_verified?: boolean;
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
  in: (...args: any[]) => DbQueryBuilder<T>;
  is: (...args: any[]) => DbQueryBuilder<T>;
  order: (...args: any[]) => DbQueryBuilder<T>;
  limit: (...args: any[]) => DbQueryBuilder<T>;
  single: <R = any>() => Promise<DbResult<R | null>>;
  maybeSingle: <R = any>() => Promise<DbResult<R | null>>;
}

export interface MobileDbClient {
  from: (relation: string) => DbQueryBuilder<any[]>;
  rpc: (fn: string, params?: Record<string, any>) => Promise<DbResult<any>>;
  channel: (...args: any[]) => any;
  removeChannel: (...args: any[]) => any;
  auth: {
    getSession: () => Promise<{ data: { session: Session | null }; error: DbError | null }>;
    getUser: () => Promise<{ data: { user: User | null }; error: DbError | null }>;
    onAuthStateChange: (cb: (event: string, session: Session | null) => void) => {
      data: { subscription: { unsubscribe: () => void } };
    };
    signInWithPassword: (credentials: { email: string; password: string }) => Promise<DbResult<{ session: Session; user: User } | null>>;
    signUp: (credentials: { email: string; password: string }) => Promise<DbResult<{ session: Session | null; user: User | null } | null>>;
    signOut: () => Promise<{ error: DbError | null }>;
    resetPasswordForEmail: (email: string) => Promise<DbResult<null>>;
  };
}

function toUser(fbUser: FirebaseUser): User {
  return {
    id: fbUser.uid,
    email: fbUser.email ?? undefined,
    email_verified: fbUser.emailVerified,
    created_at: fbUser.metadata.creationTime,
  };
}

async function toSession(fbUser: FirebaseUser | null): Promise<Session | null> {
  if (!fbUser) return null;
  const accessToken = await fbUser.getIdToken();
  return {
    access_token: accessToken,
    refresh_token: fbUser.refreshToken,
    token_type: 'bearer',
    user: toUser(fbUser),
  };
}

function toError(err: unknown): DbError {
  if (err && typeof err === 'object') {
    const e = err as { code?: string; message?: string };
    return { message: authErrorMessage(err), code: e.code };
  }
  return { message: authErrorMessage(err) };
}

function apiOnlyError(operation: string): DbError {
  return { message: `Direct mobile DB access (${operation}) is disabled; use web-api.` };
}

function makeDisabledQueryBuilder(relation: string): DbQueryBuilder<any> {
  const errResult: DbResult<null> = { data: null, error: apiOnlyError(`from(${relation})`) };
  const builder: any = {
    select: () => builder,
    insert: () => builder,
    update: () => builder,
    upsert: () => builder,
    delete: () => builder,
    eq: () => builder,
    neq: () => builder,
    gt: () => builder,
    gte: () => builder,
    lt: () => builder,
    lte: () => builder,
    in: () => builder,
    is: () => builder,
    order: () => builder,
    limit: () => builder,
    single: async () => errResult,
    maybeSingle: async () => errResult,
    then: (onFulfilled: any, onRejected: any) => Promise.resolve(errResult).then(onFulfilled, onRejected),
  };
  return builder;
}

export const sessionClient: MobileDbClient = {
  from: (relation: string) => makeDisabledQueryBuilder(relation),
  rpc: async (fn: string) => ({ data: null, error: apiOnlyError(`rpc(${fn})`) }),
  channel: () => ({ on: () => ({ subscribe: () => ({}) }), subscribe: () => ({}) }),
  removeChannel: () => undefined,
  auth: {
    getSession: async () => {
      try {
        await authReady();
        const session = await toSession(firebaseAuth.currentUser);
        return { data: { session }, error: null };
      } catch (err) {
        return { data: { session: null }, error: toError(err) };
      }
    },
    getUser: async () => {
      try {
        await authReady();
        const fbUser = firebaseAuth.currentUser;
        return { data: { user: fbUser ? toUser(fbUser) : null }, error: null };
      } catch (err) {
        return { data: { user: null }, error: toError(err) };
      }
    },
    onAuthStateChange: (cb) => {
      const unsubscribe = onAuthStateChanged(firebaseAuth, (fbUser) => {
        if (!fbUser) {
          cb('SIGNED_OUT', null);
          return;
        }
        void toSession(fbUser)
          .then((session) => cb('SIGNED_IN', session))
          .catch(() => cb('SIGNED_OUT', null));
      });
      return { data: { subscription: { unsubscribe } } };
    },
    signInWithPassword: async ({ email, password }) => {
      try {
        const cred = await signInWithEmail(email, password);
        const session = await toSession(cred.user);
        if (!session) return { data: null, error: { message: 'Could not create session.' } };
        return { data: { session, user: session.user }, error: null };
      } catch (err) {
        return { data: null, error: toError(err) };
      }
    },
    signUp: async ({ email, password }) => {
      try {
        const cred = await signUpWithEmail(email, password);
        const session = await toSession(cred.user);
        return { data: { session, user: session?.user ?? toUser(cred.user) }, error: null };
      } catch (err) {
        return { data: null, error: toError(err) };
      }
    },
    signOut: async () => {
      try {
        await signOutFirebase();
        return { error: null };
      } catch (err) {
        return { error: toError(err) };
      }
    },
    resetPasswordForEmail: async (email) => {
      try {
        await sendResetEmail(email);
        return { data: null, error: null };
      } catch (err) {
        return { data: null, error: toError(err) };
      }
    },
  },
};

export { getCurrentIdToken };
