import { NextRequest, NextResponse } from 'next/server';
import { verifySportReelRequest } from '@/lib/firebase-auth';
import { pgQuery } from '@/lib/supabase-admin';
import { enforceRateLimit } from '@/lib/ratelimit';

interface AthleteProfileRow {
  id: string;
  user_id: string;
  name: string | null;
  email: string;
  push_token: string | null;
}

const MAX_NAME_LENGTH = 120;

export async function GET(req: NextRequest) {
  const limited = await enforceRateLimit(req, 'me-profile-get', 60, 60);
  if (limited) return limited;

  const verified = await verifySportReelRequest(req);
  if (!verified) {
    return NextResponse.json({ error: 'Unauthorized' }, { status: 401 });
  }

  try {
    const result = await pgQuery<AthleteProfileRow>(
      `SELECT id, user_id, name, email, push_token
       FROM public.athlete_profiles
       WHERE user_id = $1
       LIMIT 1`,
      [verified.userId],
    );
    return NextResponse.json({ data: result.rows[0] ?? null });
  } catch {
    return NextResponse.json({ error: 'Could not load profile' }, { status: 500 });
  }
}

export async function PUT(req: NextRequest) {
  const limited = await enforceRateLimit(req, 'me-profile-put', 20, 60);
  if (limited) return limited;

  const verified = await verifySportReelRequest(req);
  if (!verified) {
    return NextResponse.json({ error: 'Unauthorized' }, { status: 401 });
  }

  let body: unknown;
  try {
    body = await req.json();
  } catch {
    return NextResponse.json({ error: 'Invalid JSON body' }, { status: 400 });
  }

  const rawName =
    body && typeof body === 'object' && 'name' in body
      ? (body as { name?: unknown }).name
      : undefined;

  if (typeof rawName !== 'string') {
    return NextResponse.json({ error: 'Name is required' }, { status: 400 });
  }

  const name = rawName.trim();
  if (!name) {
    return NextResponse.json({ error: 'Name cannot be empty' }, { status: 400 });
  }
  if (name.length > MAX_NAME_LENGTH) {
    return NextResponse.json(
      { error: `Name must be at most ${MAX_NAME_LENGTH} characters` },
      { status: 400 },
    );
  }

  try {
    const email = verified.email ?? '';
    const result = await pgQuery<AthleteProfileRow>(
      `INSERT INTO public.athlete_profiles (user_id, name, email)
       VALUES ($1, $2, $3)
       ON CONFLICT (user_id)
       DO UPDATE SET
         name = EXCLUDED.name,
         email = COALESCE(NULLIF(EXCLUDED.email, ''), public.athlete_profiles.email)
       RETURNING id, user_id, name, email, push_token`,
      [verified.userId, name, email],
    );
    return NextResponse.json({ data: result.rows[0] ?? null });
  } catch {
    return NextResponse.json({ error: 'Could not save profile' }, { status: 500 });
  }
}
