/**
 * Public (non-secret) client configuration.
 */

function fromEnv(value: string | undefined, fallback: string): string {
  const trimmed = value?.trim();
  return trimmed ? trimmed : fallback;
}

export const API_BASE_URL = fromEnv(
  process.env.EXPO_PUBLIC_API_BASE_URL,
  'https://sportreel.d2ryf.com'
);

export const APP_DOMAIN = fromEnv(
  process.env.EXPO_PUBLIC_APP_DOMAIN,
  'sportreel.d2ryf.com'
);
