import { applicationDefault, getApps, initializeApp, type App } from 'firebase-admin/app';
import { getAuth, type DecodedIdToken, type TenantAwareAuth } from 'firebase-admin/auth';
import { pgQuery } from '@/lib/supabase-admin';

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

/**
 * Verifies a Firebase Identity Platform ID token strictly for the SportReel tenant.
 * Fails closed when env config is missing, tenant mismatches, email is unverified,
 * or the token originates from phone auth (TOTP only).
 */
export async function verifySportReelToken(token: string): Promise<VerifiedSportReelUser | null> {
  const tenantId = getSportReelTenantId();
  const tenantAuth = getSportReelTenantAuth();

  let decoded: DecodedIdToken;
  try {
    decoded = await tenantAuth.verifyIdToken(token, true);
  } catch {
    return null;
  }

  if (decoded.firebase?.tenant !== tenantId) {
    return null;
  }

  if (decoded.email_verified !== true) {
    return null;
  }

  if (decoded.firebase?.sign_in_provider === 'phone') {
    return null;
  }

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

export async function verifySportReelRequest(req: Request): Promise<VerifiedSportReelUser | null> {
  const token = extractBearerToken(req.headers.get('authorization'));
  if (!token) return null;
  try {
    return await verifySportReelToken(token);
  } catch {
    return null;
  }
}

export async function deleteSportReelAuthUser(firebaseUid: string): Promise<void> {
  const tenantAuth = getSportReelTenantAuth();
  await tenantAuth.deleteUser(firebaseUid);
}
