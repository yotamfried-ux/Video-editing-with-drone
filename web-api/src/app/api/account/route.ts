import { NextRequest, NextResponse } from 'next/server';
import { deleteSportReelAuthUser, verifySportReelRequest } from '@/lib/firebase-auth';
import { pgQuery } from '@/lib/supabase-admin';
import { enforceRateLimit } from '@/lib/ratelimit';

/**
 * Delete the caller's own account (App Store guideline 5.1.1(v), Google Play account-deletion policy).
 *
 * The caller proves who they are with their Firebase ID token (SportReel tenant); the user id
 * to delete is read from the verified token and mapped to `public.app_users.id`, never from the
 * request body. Deleting the `app_users` row cascades to athlete_profiles and push_tokens and
 * detaches support tickets and suggestions (ON DELETE SET NULL). Purchase records are kept as
 * financial records. Finally, the Firebase tenant auth user is deleted.
 */
export async function DELETE(req: NextRequest) {
  const limited = await enforceRateLimit(req, 'account-delete', 5, 60);
  if (limited) return limited;

  const verified = await verifySportReelRequest(req);
  if (!verified) return NextResponse.json({ error: 'Unauthorized' }, { status: 401 });

  try {
    // Explicit as well as by cascade: a database without the foreign key must not keep notifying.
    await pgQuery('DELETE FROM public.athlete_follows WHERE user_id = $1', [verified.userId]);
    await pgQuery('DELETE FROM public.app_users WHERE id = $1 AND tenant_id = $2', [
      verified.userId,
      verified.tenantId,
    ]);
    await deleteSportReelAuthUser(verified.firebaseUid);
  } catch {
    return NextResponse.json({ error: 'Could not delete account' }, { status: 500 });
  }
  return NextResponse.json({ deleted: true });
}
