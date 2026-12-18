import { apiFetch, type ApiFetchOptions } from './api';
import { getCurrentIdToken } from './firebase';

/** The signed-in user's Firebase ID token, or null when signed out. */
export async function accessToken(): Promise<string | null> {
  return getCurrentIdToken();
}

/** apiFetch with the user's own token. Throws when nobody is signed in. */
export async function authedFetch<T>(path: string, options?: ApiFetchOptions): Promise<T> {
  const token = await accessToken();
  if (!token) throw new Error('Please sign in first.');
  return apiFetch<T>(path, { ...options, headers: { ...options?.headers, Authorization: `Bearer ${token}` } });
}
