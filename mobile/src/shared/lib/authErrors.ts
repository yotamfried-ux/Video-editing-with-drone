const MESSAGES: Record<string, string> = {
  'auth/invalid-credential': 'The email or password is not right.',
  'auth/wrong-password': 'The email or password is not right.',
  'auth/user-not-found': 'The email or password is not right.',
  'auth/invalid-email': 'That does not look like an email address.',
  'auth/missing-email': 'Enter your email address.',
  'auth/user-disabled': 'This account was disabled. Contact support.',
  'auth/email-already-in-use': 'There is already an account with this email. Sign in instead.',
  'auth/weak-password': 'Choose a stronger password, at least 6 characters.',
  'auth/password-does-not-meet-requirements': 'Choose a stronger password, with letters and numbers.',
  'auth/too-many-requests': 'Too many attempts. Wait a few minutes and try again.',
  'auth/network-request-failed': 'No connection. Check your internet and try again.',
  'auth/multi-factor-auth-required': 'This account needs an authenticator code, which this screen does not support yet.',
  'auth/expired-action-code': 'This link is too old. Ask for a new one.',
  'auth/invalid-action-code': 'This link was already used or is too old.',
  'auth/requires-recent-login': 'Sign in again to continue.',
};

/** What to show the user for a Firebase Auth failure. The SDK's own text names internals and codes. */
export function authErrorMessage(err: unknown): string {
  const code = err && typeof err === 'object' ? (err as { code?: unknown }).code : undefined;
  if (typeof code === 'string' && MESSAGES[code]) return MESSAGES[code];
  return 'Something went wrong. Please try again.';
}
