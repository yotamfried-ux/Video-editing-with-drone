import { apiFetch } from '@/shared/lib/api';
import { getCurrentIdToken, signOutFirebase } from '@/shared/lib/firebase';

/**
 * Permanently delete the signed-in account (App Store 5.1.1(v), Google Play account deletion).
 * The server identifies the account from the caller's verified Firebase ID token.
 */
export async function deleteAccount(): Promise<void> {
  const accessToken = await getCurrentIdToken();
  if (!accessToken) throw new Error('Please sign in again to delete your account.');
  await apiFetch<{ deleted: boolean }>('/api/account', {
    method: 'DELETE',
    headers: { Authorization: `Bearer ${accessToken}` },
  });
  await signOutFirebase().catch(() => {});
}
