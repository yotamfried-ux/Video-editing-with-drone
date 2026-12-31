import { ApiError, apiFetch } from './api';
import { getApp, getApps, initializeApp, type FirebaseApp } from 'firebase/app';
import {
  TotpMultiFactorGenerator,
  applyActionCode,
  browserLocalPersistence,
  confirmPasswordReset,
  connectAuthEmulator,
  createUserWithEmailAndPassword,
  getMultiFactorResolver,
  indexedDBLocalPersistence,
  initializeAuth,
  multiFactor,
  onAuthStateChanged,
  sendEmailVerification,
  sendPasswordResetEmail,
  signInWithEmailAndPassword,
  signOut,
  verifyPasswordResetCode,
  type Auth,
  type MultiFactorError,
  type MultiFactorResolver,
  type TotpSecret,
  type User as FirebaseUser,
} from 'firebase/auth';

function getFirebaseConfig() {
  const apiKey = process.env.EXPO_PUBLIC_FIREBASE_API_KEY?.trim();
  const authDomain = process.env.EXPO_PUBLIC_FIREBASE_AUTH_DOMAIN?.trim();
  const projectId = process.env.EXPO_PUBLIC_FIREBASE_PROJECT_ID?.trim();
  if (!apiKey || !authDomain || !projectId) {
    throw new Error(
      'Missing Firebase config: set EXPO_PUBLIC_FIREBASE_API_KEY, EXPO_PUBLIC_FIREBASE_AUTH_DOMAIN, and EXPO_PUBLIC_FIREBASE_PROJECT_ID.',
    );
  }
  return { apiKey, authDomain, projectId };
}

function getTenantId(): string {
  const tenantId = process.env.EXPO_PUBLIC_FIREBASE_TENANT_ID_SPORTREEL?.trim();
  if (!tenantId) {
    throw new Error('Missing EXPO_PUBLIC_FIREBASE_TENANT_ID_SPORTREEL.');
  }
  return tenantId;
}

const app: FirebaseApp = getApps().length > 0 ? getApp() : initializeApp(getFirebaseConfig());
// Where the sign-in is kept is chosen once, here. Choosing it later (setPersistence) moves it on every page load, and for
// a moment it is in neither place. IndexedDB is only read, for a sign-in that an earlier version left there.
const authInstance: Auth = initializeAuth(app, { persistence: [browserLocalPersistence, indexedDBLocalPersistence] });
authInstance.tenantId = getTenantId();
// Local end-to-end runs only: production builds never set this variable.
const emulatorUrl = process.env.EXPO_PUBLIC_FIREBASE_AUTH_EMULATOR_URL?.trim();
if (emulatorUrl) connectAuthEmulator(authInstance, emulatorUrl, { disableWarnings: true });

export const firebaseAuth: Auth = authInstance;
export { onAuthStateChanged, type FirebaseUser, type MultiFactorResolver, type TotpSecret };

/**
 * Resolves once the persisted sign-in was restored. Until then `currentUser` is null for a signed-in user,
 * so reading it on a fresh page load looks exactly like being signed out.
 */
export function authReady(): Promise<void> {
  return firebaseAuth.authStateReady();
}

export async function getCurrentIdToken(forceRefresh = false): Promise<string | null> {
  await authReady();
  const user = firebaseAuth.currentUser;
  if (!user) return null;
  return user.getIdToken(forceRefresh);
}

export async function signInWithEmail(email: string, password: string) {
  return signInWithEmailAndPassword(firebaseAuth, email.trim(), password);
}

/**
 * Our server sends the message, from our own domain and in our design. When it cannot, Firebase's plain message goes out
 * instead: a message that may land in spam is better than none.
 */
async function sendAuthMail(body: { kind: 'confirm' | 'reset'; email?: string }, token: string | null, fallback: () => Promise<void>) {
  try {
    await apiFetch('/api/auth/email', {
      method: 'POST',
      body: JSON.stringify(body),
      headers: token ? { Authorization: `Bearer ${token}` } : undefined,
      timeoutMs: 15_000,
    });
  } catch (err) {
    if (err instanceof ApiError && err.status === 429) throw Object.assign(new Error('Too many requests'), { code: 'auth/too-many-requests' });
    if (err instanceof ApiError && err.status === 400) throw Object.assign(new Error('Invalid email'), { code: 'auth/invalid-email' });
    await fallback();
  }
}

export async function signUpWithEmail(email: string, password: string) {
  const cred = await createUserWithEmailAndPassword(firebaseAuth, email.trim(), password);
  await sendVerificationEmail(cred.user);
  return cred;
}

export async function sendVerificationEmail(user?: FirebaseUser | null) {
  const target = user ?? firebaseAuth.currentUser;
  if (!target) throw new Error('Not signed in');
  await sendAuthMail({ kind: 'confirm' }, await target.getIdToken(), () => sendEmailVerification(target));
}

/** Re-reads the account after the user opened the link in the verification email. */
export async function refreshEmailVerified(): Promise<boolean> {
  await authReady();
  const user = firebaseAuth.currentUser;
  if (!user) return false;
  await user.reload();
  if (!user.emailVerified) return false;
  // The API reads `email_verified` from the token, so the old token must be replaced.
  await user.getIdToken(true);
  return true;
}

export async function sendResetEmail(email: string) {
  const address = email.trim();
  await sendAuthMail({ kind: 'reset', email: address }, null, () => sendPasswordResetEmail(firebaseAuth, address));
}

/** Uses the code from a confirmation message. */
export async function confirmEmail(code: string) {
  await applyActionCode(firebaseAuth, code);
}

/** The address that a password code belongs to. Throws when the code was used or is too old. */
export async function emailOfResetCode(code: string): Promise<string> {
  return verifyPasswordResetCode(firebaseAuth, code);
}

export async function setNewPassword(code: string, password: string) {
  await confirmPasswordReset(firebaseAuth, code, password);
}

export async function signOutFirebase() {
  await signOut(firebaseAuth);
}

export function getTotpEnrolledFactors(user?: FirebaseUser | null) {
  const target = user ?? firebaseAuth.currentUser;
  if (!target) return [];
  return multiFactor(target).enrolledFactors.filter((f) => f.factorId === TotpMultiFactorGenerator.FACTOR_ID);
}

export async function enrollTotpStart(user?: FirebaseUser | null): Promise<TotpSecret> {
  const target = user ?? firebaseAuth.currentUser;
  if (!target) throw new Error('Not signed in');
  const session = await multiFactor(target).getSession();
  return TotpMultiFactorGenerator.generateSecret(session);
}

export async function enrollTotpFinalize(
  secret: TotpSecret,
  verificationCode: string,
  displayName = 'Authenticator App',
  user?: FirebaseUser | null,
) {
  const target = user ?? firebaseAuth.currentUser;
  if (!target) throw new Error('Not signed in');
  const assertion = TotpMultiFactorGenerator.assertionForEnrollment(secret, verificationCode.trim());
  await multiFactor(target).enroll(assertion, displayName);
}

export async function unenrollTotpFactor(factorUid: string, user?: FirebaseUser | null) {
  const target = user ?? firebaseAuth.currentUser;
  if (!target) throw new Error('Not signed in');
  await multiFactor(target).unenroll(factorUid);
}

export function getTotpResolver(error: unknown): MultiFactorResolver | null {
  if (!error || typeof error !== 'object') return null;
  const code = (error as { code?: string }).code;
  if (code !== 'auth/multi-factor-auth-required') return null;
  return getMultiFactorResolver(firebaseAuth, error as MultiFactorError);
}

export async function resolveTotpSignIn(resolver: MultiFactorResolver, verificationCode: string) {
  const totpHint = resolver.hints.find((h) => h.factorId === TotpMultiFactorGenerator.FACTOR_ID);
  if (!totpHint) throw new Error('No TOTP factor enrolled on this account.');
  const assertion = TotpMultiFactorGenerator.assertionForSignIn(totpHint.uid, verificationCode.trim());
  return resolver.resolveSignIn(assertion);
}
