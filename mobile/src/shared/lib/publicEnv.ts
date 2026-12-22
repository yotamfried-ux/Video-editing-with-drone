function fromEnv(value: string | undefined, fallback: string): string {
  const trimmed = value?.trim();
  return trimmed ? trimmed : fallback;
}

function defaultWebApiBaseUrl(): string {
  if (typeof window !== 'undefined' && window.location) {
    // Standalone Expo dev server runs on 8081/19006; Cloud Run co-hosted Next.js serves /api/* same-origin.
    if (window.location.port !== '8081' && window.location.port !== '19006') {
      return '';
    }
  }
  return 'https://sportreel.d2ryf.com';
}

export const API_BASE_URL = process.env.EXPO_PUBLIC_API_BASE_URL?.trim()
  ? process.env.EXPO_PUBLIC_API_BASE_URL.trim()
  : defaultWebApiBaseUrl();

function defaultAppDomain(): string {
  if (typeof window !== 'undefined' && window.location?.host) {
    return window.location.host;
  }
  return 'sportreel.d2ryf.com';
}

export const APP_DOMAIN = fromEnv(
  process.env.EXPO_PUBLIC_APP_DOMAIN,
  defaultAppDomain()
);
