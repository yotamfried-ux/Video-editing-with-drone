import { applicationDefault, getApps, initializeApp, type App } from 'firebase-admin/app';
import { getAuth, type DecodedIdToken, type TenantAwareAuth } from 'firebase-admin/auth';
import { pgQuery } from '@/lib/database';

export interface VerifiedSportReelUser {
  userId: string;
  firebaseUid: string;
  tenantId: string;
  email: string | null;
  decoded: DecodedIdToken;
}

const DEFAULT_APP_NAME = 'sportreel-firebase-admin';

function requireEnv(name: 'FIREBASE_PROJECT_ID' | 'FIREBASE_TENANT_ID_SPORTREEL'): string {
  const value = process.env[name]?.trim();
  if (!value) {
    throw new Error(`Missing required environment variable: ${name}`);
  }
  return value;
}

export function getSportReelTenantId(): string {
  return requireEnv('FIREBASE_TENANT_ID_SPORTREEL');
}

function getFirebaseAdminApp(): App {
  const projectId = requireEnv('FIREBASE_PROJECT_ID');
  const existing = getApps().find((app) => app.name === DEFAULT_APP_NAME);
  if (existing) return existing;
  return initializeApp(
    {
      credential: applicationDefault(),
      projectId,
    },
    DEFAULT_APP_NAME,
  );
}

export function getSportReelTenantAuth(): TenantAwareAuth {
  const app = getFirebaseAdminApp();
  const tenantId = getSportReelTenantId();
  return getAuth(app).tenantManager().authForTenant(tenantId);
}

export function extractBearerToken(authorizationHeader: string | null): string | null {
  const header = authorizationHeader ?? '';
  if (!header.toLowerCase().startsWith('bearer ')) return null;
  const token = header.slice(7).trim();
  return token.length > 0 ? token : null;
}

interface AppUserRow {
  id: string;
  tenant_id: string;
  firebase_uid: string;
  email: string | null;
}

export async function upsertAppUser(input: {
  tenantId: string;
  firebaseUid: string;
  email: string | null;
}): Promise<AppUserRow> {
  const normalizedEmail = input.email ? input.email.trim().toLowerCase() : null;
  const result = await pgQuery<AppUserRow>(
    `INSERT INTO public.app_users (tenant_id, firebase_uid, email)
     VALUES ($1, $2, $3)
     ON CONFLICT (tenant_id, firebase_uid)
     DO UPDATE SET email = COALESCE(EXCLUDED.email, public.app_users.email)
     RETURNING id, tenant_id, firebase_uid, email`,
    [input.tenantId, input.firebaseUid, normalizedEmail],
  );
  if (result.rows.length === 0) {
    throw new Error('Failed to upsert app_users record');
  }
  return result.rows[0];
}

/** Failures that are about the token or its account. Any other one means that we could not check it. */
const REFUSED_TOKEN = new Set([
  'auth/argument-error', 'auth/invalid-argument', 'auth/invalid-id-token', 'auth/id-token-expired', 'auth/id-token-revoked',
  'auth/mismatching-tenant-id', 'auth/user-disabled', 'auth/user-not-found',
]);

/** The token's claims when it belongs to the SportReel tenant and not to phone sign-in. The email may still be unconfirmed. */
async function decodeSportReelToken(token: string): Promise<DecodedIdToken | null> {
  const tenantId = getSportReelTenantId();
  let decoded: DecodedIdToken;
  try {
    decoded = await getSportReelTenantAuth().verifyIdToken(token, true);
  } catch (error) {
    const code = (error as { code?: string }).code ?? 'unknown';
    if (REFUSED_TOKEN.has(code)) return null;
    // Typically a missing permission in the Firebase project. Answering "signed out" would hide it.
    console.error('Sign-in could not be checked', code);
    throw error;
  }
  if (decoded.firebase?.tenant !== tenantId || decoded.firebase?.sign_in_provider === 'phone') return null;
  return decoded;
}

/**
 * Verifies a Firebase Identity Platform ID token strictly for the SportReel tenant.
 * Fails closed when env config is missing, tenant mismatches, email is unverified,
 * or the token originates from phone auth (TOTP only).
 */
export async function verifySportReelToken(token: string): Promise<VerifiedSportReelUser | null> {
  const tenantId = getSportReelTenantId();
  const decoded = await decodeSportReelToken(token);
  if (!decoded || decoded.email_verified !== true) return null;

  const row = await upsertAppUser({
    tenantId,
    firebaseUid: decoded.uid,
    email: decoded.email ?? null,
  });

  return {
    userId: row.id,
    firebaseUid: decoded.uid,
    tenantId,
    email: row.email,
    decoded,
  };
}

/** Null when nobody is signed in. Throws, so that the route answers 500, when the sign-in could not be checked. */
export async function verifySportReelRequest(req: Request): Promise<VerifiedSportReelUser | null> {
  const token = extractBearerToken(req.headers.get('authorization'));
  return token ? verifySportReelToken(token) : null;
}

export async function deleteSportReelAuthUser(firebaseUid: string): Promise<void> {
  const tenantAuth = getSportReelTenantAuth();
  await tenantAuth.deleteUser(firebaseUid);
}

/** Who asks for a confirmation message. The only place that accepts an unconfirmed address: it gives access to nothing. */
export async function addressToConfirm(req: Request): Promise<{ uid: string; email: string; confirmed: boolean } | null> {
  const token = extractBearerToken(req.headers.get('authorization'));
  const decoded = token ? await decodeSportReelToken(token) : null;
  return decoded?.email ? { uid: decoded.uid, email: decoded.email, confirmed: decoded.email_verified === true } : null;
}

/** The one-time code that the app exchanges with Firebase, or null when no account has this address. */
export async function createEmailCode(kind: 'confirm' | 'reset', email: string): Promise<string | null> {
  const auth = getSportReelTenantAuth();
  try {
    await auth.getUserByEmail(email);
  } catch (error) {
    if ((error as { code?: string }).code === 'auth/user-not-found') return null;
    throw error;
  }
  const link = kind === 'confirm' ? await auth.generateEmailVerificationLink(email) : await auth.generatePasswordResetLink(email);
  const code = new URL(link).searchParams.get('oobCode');
  if (!code) throw new Error('The sign-in service returned a link without a code');
  return code;
}

let signInCheck: { ok: boolean; until: number } | null = null;

/** Whether this service may read accounts, which every signed-in request needs. Asks at most once a minute. */
export async function canCheckSignIns(): Promise<boolean> {
  if (signInCheck && Date.now() < signInCheck.until) return signInCheck.ok;
  let ok = true;
  try {
    await getSportReelTenantAuth().getUserByEmail('health-check@example.com');
  } catch (error) {
    const code = (error as { code?: string }).code ?? 'unknown';
    ok = code === 'auth/user-not-found';
    if (!ok) console.error('Sign-in service check failed', code);
  }
  signInCheck = { ok, until: Date.now() + 60_000 };
  return ok;
}
