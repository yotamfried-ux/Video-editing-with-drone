import { NextRequest } from 'next/server';
import { verifySportReelRequest } from '@/lib/firebase-auth';

/**
 * The signed-in app user behind a request, from their Firebase Identity Platform
 * ID token (`Authorization: Bearer <token>`), strictly scoped to the SportReel tenant.
 * Returns the internal `public.app_users.id` UUID, or null when missing/invalid.
 */
export async function userIdFromRequest(req: NextRequest): Promise<string | null> {
  const verified = await verifySportReelRequest(req);
  return verified?.userId ?? null;
}
