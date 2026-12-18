import { NextRequest, NextResponse } from 'next/server';
import { userIdFromRequest } from '@/lib/user-auth';
import { pgQuery } from '@/lib/supabase-admin';
import { enforceRateLimit } from '@/lib/ratelimit';

interface PushTokenRow {
  user_id: string;
  token: string;
  platform: string;
  updated_at: string;
}

const MAX_TOKEN_LENGTH = 512;
const ALLOWED_PLATFORMS = new Set(['ios', 'android', 'web', 'windows', 'macos']);

export async function POST(req: NextRequest) {
  const limited = await enforceRateLimit(req, 'push-token', 20, 60);
  if (limited) return limited;

  const userId = await userIdFromRequest(req);
  if (!userId) {
    return NextResponse.json({ error: 'Unauthorized' }, { status: 401 });
  }

  let body: unknown;
  try {
    body = await req.json();
  } catch {
    return NextResponse.json({ error: 'Invalid JSON body' }, { status: 400 });
  }

  const record = body && typeof body === 'object' ? (body as Record<string, unknown>) : null;
  const rawToken = record?.token;
  const rawPlatform = record?.platform;

  if (typeof rawToken !== 'string') {
    return NextResponse.json({ error: 'Push token is required' }, { status: 400 });
  }
  const token = rawToken.trim();
  if (!token || token.length > MAX_TOKEN_LENGTH) {
    return NextResponse.json({ error: 'Invalid push token' }, { status: 400 });
  }

  if (typeof rawPlatform !== 'string' || !ALLOWED_PLATFORMS.has(rawPlatform)) {
    return NextResponse.json({ error: 'Invalid platform' }, { status: 400 });
  }

  try {
    const result = await pgQuery<PushTokenRow>(
      `INSERT INTO public.push_tokens (user_id, token, platform, updated_at)
       VALUES ($1, $2, $3, now())
       ON CONFLICT (user_id, platform)
       DO UPDATE SET token = EXCLUDED.token, updated_at = now()
       RETURNING user_id, token, platform, updated_at`,
      [userId, token, rawPlatform],
    );
    return NextResponse.json({ data: result.rows[0] ?? null });
  } catch {
    return NextResponse.json({ error: 'Could not save push token' }, { status: 500 });
  }
}
