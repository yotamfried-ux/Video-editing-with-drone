const ENV_KEYS = [
  'EXPO_PUBLIC_API_BASE_URL',
  'EXPO_PUBLIC_APP_DOMAIN',
] as const;

function loadPublicEnv(overrides: Partial<Record<string, string>>) {
  const saved: Record<string, string | undefined> = {};
  for (const k of ENV_KEYS) {
    saved[k] = process.env[k];
    delete process.env[k];
  }
  for (const [k, v] of Object.entries(overrides)) {
    if (v !== undefined) process.env[k] = v;
  }
  jest.resetModules();
  try {
    // eslint-disable-next-line @typescript-eslint/no-require-imports
    return require('./publicEnv') as typeof import('./publicEnv');
  } finally {
    for (const k of ENV_KEYS) {
      if (saved[k] === undefined) delete process.env[k];
      else process.env[k] = saved[k];
    }
  }
}

describe('publicEnv', () => {
  it('provides Cloud Run defaults on a fresh clone with no mobile/.env', () => {
    const env = loadPublicEnv({});
    expect(env.API_BASE_URL).toBe('https://sportreel.d2ryf.com');
    expect(env.APP_DOMAIN).toBe('sportreel.d2ryf.com');
  });

  it('honors EXPO_PUBLIC_* overrides', () => {
    const env = loadPublicEnv({
      EXPO_PUBLIC_API_BASE_URL: 'https://staging.example.com',
      EXPO_PUBLIC_APP_DOMAIN: 'staging.example.com',
    });
    expect(env.API_BASE_URL).toBe('https://staging.example.com');
    expect(env.APP_DOMAIN).toBe('staging.example.com');
  });

  it('falls back when env values are blank or whitespace', () => {
    const env = loadPublicEnv({
      EXPO_PUBLIC_API_BASE_URL: '   ',
      EXPO_PUBLIC_APP_DOMAIN: '',
    });
    expect(env.API_BASE_URL).toBe('https://sportreel.d2ryf.com');
    expect(env.APP_DOMAIN).toBe('sportreel.d2ryf.com');
  });

  it('matches eas.json build profiles', () => {
    const env = loadPublicEnv({});
    // eslint-disable-next-line @typescript-eslint/no-require-imports
    const eas = require('../../../eas.json');
    for (const profile of Object.values(eas.build) as Array<{ env: Record<string, string> }>) {
      expect(profile.env.EXPO_PUBLIC_API_BASE_URL).toBe(env.API_BASE_URL);
    }
  });
});
